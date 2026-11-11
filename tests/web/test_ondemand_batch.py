import asyncio
import time

import pytest
from fastapi.testclient import TestClient
from jobagent import db as dbmod
from jobagent.web import app as app_module
from jobagent.web.app import create_app


def _wait_for(predicate, timeout=5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return False


@pytest.fixture
def client(tmp_path, monkeypatch):
    async def fake_run(url_or_text, conn, output_root, job_id, app_id, stop_after_scoring=False):
        dbmod.update_application(conn, app_id, status="ready", cover_letter="Dear C",
                                 critiques_json='[]', tailoring_json='{"applied": [], "failed": []}')
        return app_id
    monkeypatch.setattr(app_module, "run_ondemand", fake_run)
    app = create_app(tmp_path / "t.db", tmp_path / "out")
    return TestClient(app)


# --- batch endpoint: back-compat, multi-input, rejection -------------------

def test_single_input_still_returns_application_id(client):
    r = client.post("/api/packs", json={"input": "some ad text"})
    assert r.status_code == 200
    body = r.json()
    assert "application_id" in body and "application_ids" not in body


def test_multi_input_creates_one_row_per_entry(client):
    r = client.post("/api/packs", json={
        "inputs": ["https://a.example/1", "  https://b.example/2  ", "", "   "],
    })
    assert r.status_code == 200
    body = r.json()
    assert "application_ids" in body
    ids = body["application_ids"]
    assert len(ids) == 2  # blanks dropped
    for aid in ids:
        assert client.get(f"/api/packs/{aid}").status_code == 200


def test_blank_single_input_rejected(client):
    assert client.post("/api/packs", json={"input": "   "}).status_code == 400


def test_batch_all_blank_rejected(client):
    assert client.post("/api/packs", json={"inputs": ["", "   "]}).status_code == 400


def test_batch_oversized_rejected(client):
    r = client.post("/api/packs", json={"inputs": [f"https://x.example/{i}" for i in range(26)]})
    assert r.status_code == 400
    assert "25" in r.json()["detail"]


def test_batch_within_cap_accepted(client):
    r = client.post("/api/packs", json={"inputs": [f"https://x.example/{i}" for i in range(25)]})
    assert r.status_code == 200
    assert len(r.json()["application_ids"]) == 25


def test_url_entry_stored_on_apply_url_text_entry_on_description(tmp_path, client):
    # job/application rows are created synchronously inside the request
    # handler, before any worker runs -- so this needs no timing games.
    r = client.post("/api/packs", json={"inputs": ["https://a.example/1", "full ad text pasted here"]})
    ids = r.json()["application_ids"]
    conn = dbmod.connect(tmp_path / "t.db")
    row1 = conn.execute("SELECT apply_url, description FROM jobs j JOIN applications a ON a.job_id = j.id WHERE a.id = ?", (ids[0],)).fetchone()
    row2 = conn.execute("SELECT apply_url, description FROM jobs j JOIN applications a ON a.job_id = j.id WHERE a.id = ?", (ids[1],)).fetchone()
    assert row1["apply_url"] == "https://a.example/1" and row1["description"] == ""
    assert row2["apply_url"] == "" and row2["description"] == "full ad text pasted here"


# --- bounded worker pool: pending -> generating, semaphore bound -----------

def test_new_rows_start_pending_before_worker_flips_them(tmp_path, monkeypatch):
    started = asyncio.Event()
    proceed = asyncio.Event()

    async def stub(url_or_text, conn, output_root, job_id, app_id, stop_after_scoring=False):
        started.set()
        await proceed.wait()
        dbmod.update_application(conn, app_id, status="ready")
        return app_id
    monkeypatch.setattr(app_module, "run_ondemand", stub)
    app = create_app(tmp_path / "t.db", tmp_path / "out")
    with TestClient(app) as c:
        r = c.post("/api/packs", json={"input": "https://a.example/1"})
        app_id = r.json()["application_id"]
        # by the time the request returned, the worker has had a chance to run
        # up to (and including) its await point, i.e. status is "generating".
        assert c.get(f"/api/packs/{app_id}").json()["status"] == "generating"


def test_semaphore_bounds_concurrency(tmp_path, monkeypatch):
    monkeypatch.setenv("JOBAGENT_ONDEMAND_CONCURRENCY", "2")
    current = 0
    max_seen = 0

    async def stub(url_or_text, conn, output_root, job_id, app_id, stop_after_scoring=False):
        nonlocal current, max_seen
        current += 1
        max_seen = max(max_seen, current)
        await asyncio.sleep(0.05)
        current -= 1
        dbmod.update_application(conn, app_id, status="ready")
        return app_id
    monkeypatch.setattr(app_module, "run_ondemand", stub)
    app = create_app(tmp_path / "t.db", tmp_path / "out")
    assert app.state.ondemand_concurrency == 2

    with TestClient(app) as c:
        r = c.post("/api/packs", json={"inputs": [f"https://x.example/{i}" for i in range(6)]})
        ids = r.json()["application_ids"]

        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            statuses = [c.get(f"/api/packs/{i}").json()["status"] for i in ids]
            if all(s == "ready" for s in statuses):
                break
            time.sleep(0.02)
        else:
            pytest.fail(f"batch never finished, last statuses: {statuses}")

    assert max_seen <= 2
    assert max_seen >= 2  # proves it actually ran more than one at a time


# --- startup recovery -------------------------------------------------------

def test_startup_requeues_pending_and_fails_generating(tmp_path, monkeypatch):
    db_path = tmp_path / "t.db"
    conn = dbmod.connect(db_path)

    jid1 = dbmod.create_job(conn, title="(queued)", company="", location="", source="ondemand",
                            apply_url="https://example.com/job1", description="")
    pending_id = dbmod.create_application(conn, jid1, "pending")

    jid2 = dbmod.create_job(conn, title="(queued)", company="", location="", source="ondemand",
                            apply_url="https://example.com/job2", description="")
    generating_id = dbmod.create_application(conn, jid2, "generating")
    dbmod.update_application(conn, generating_id, stage="Tailoring the CV, round 1 of 3")

    jid3 = dbmod.create_job(conn, title="(queued)", company="", location="", source="ondemand",
                            apply_url="", description="")
    unrecoverable_id = dbmod.create_application(conn, jid3, "pending")
    conn.close()

    async def fake_run(url_or_text, c, output_root, job_id, app_id, stop_after_scoring=False):
        dbmod.update_application(c, app_id, status="ready")
        return app_id
    monkeypatch.setattr(app_module, "run_ondemand", fake_run)

    app = create_app(db_path, tmp_path / "out")
    with TestClient(app) as c:
        pending_row = c.get(f"/api/packs/{pending_id}").json()
        generating_row = c.get(f"/api/packs/{generating_id}").json()
        unrecoverable_row = c.get(f"/api/packs/{unrecoverable_id}").json()

    assert pending_row["status"] == "ready"  # re-queued and ran to completion
    assert generating_row["status"] == "failed"
    assert "restart" in generating_row["error"].lower()
    assert not generating_row["stage"]  # a failed pack must not still show an in-flight stage
    assert unrecoverable_row["status"] == "failed"
    assert "resubmit" in unrecoverable_row["error"].lower()


def test_concurrency_env_parsed_defensively(tmp_path, monkeypatch):
    monkeypatch.delenv("JOBAGENT_ONDEMAND_CONCURRENCY", raising=False)
    assert create_app(tmp_path / "a.db", tmp_path / "out").state.ondemand_concurrency == 3

    monkeypatch.setenv("JOBAGENT_ONDEMAND_CONCURRENCY", "not-a-number")
    assert create_app(tmp_path / "b.db", tmp_path / "out").state.ondemand_concurrency == 3

    monkeypatch.setenv("JOBAGENT_ONDEMAND_CONCURRENCY", "0")
    assert create_app(tmp_path / "c.db", tmp_path / "out").state.ondemand_concurrency == 3

    monkeypatch.setenv("JOBAGENT_ONDEMAND_CONCURRENCY", "-1")
    assert create_app(tmp_path / "d.db", tmp_path / "out").state.ondemand_concurrency == 3

    monkeypatch.setenv("JOBAGENT_ONDEMAND_CONCURRENCY", "7")
    assert create_app(tmp_path / "e.db", tmp_path / "out").state.ondemand_concurrency == 7


def test_a_note_becomes_scoped_evidence_before_the_pipeline_runs(tmp_path, monkeypatch):
    # The whole point: the scorer, the tailorer and both critics see what he knows on
    # the FIRST pass, instead of him challenging a critique written without it.
    seen = {}

    async def fake_run(input_, conn, output_root, job_id, app_id, stop_after_scoring=False):
        seen["evidence_at_start"] = dbmod.evidence_for_application(conn, app_id)
        dbmod.update_application(conn, app_id, status="ready")
    monkeypatch.setattr(app_module, "run_ondemand", fake_run)

    async def split(text, ad_context=""):
        return [
            {"text": "their careers page says remote", "scope": "job"},
            {"text": "I have CARLA experience", "scope": "career"},
        ]
    monkeypatch.setattr(app_module, "split_evidence", split)

    app = create_app(tmp_path / "t.db", tmp_path / "out")
    conn = dbmod.connect(tmp_path / "t.db")
    with TestClient(app) as client:
        app_id = client.post("/api/packs", json={
            "input": "https://example.com/jobs/1",
            "note": "their page says remote, and I have CARLA experience",
        }).json()["application_id"]
        assert _wait_for(lambda: dbmod.get_application(conn, app_id)["status"] == "ready")

    assert sorted(seen["evidence_at_start"]) == sorted([
        "I have CARLA experience", "their careers page says remote"])
    scopes = {e["text"]: e["scope"] for e in dbmod.list_evidence(conn)}
    assert scopes["their careers page says remote"] == "job"
    assert scopes["I have CARLA experience"] == "career"


def test_submitting_without_a_note_stores_nothing(tmp_path, monkeypatch):
    async def fake_run(input_, conn, output_root, job_id, app_id, stop_after_scoring=False):
        dbmod.update_application(conn, app_id, status="ready")
    monkeypatch.setattr(app_module, "run_ondemand", fake_run)

    async def never(text, ad_context=""):
        raise AssertionError("no note, so nothing should be classified")
    monkeypatch.setattr(app_module, "split_evidence", never)

    app = create_app(tmp_path / "t.db", tmp_path / "out")
    conn = dbmod.connect(tmp_path / "t.db")
    with TestClient(app) as client:
        app_id = client.post("/api/packs", json={"input": "ad text"}).json()["application_id"]
        assert _wait_for(lambda: dbmod.get_application(conn, app_id)["status"] == "ready")
    assert dbmod.list_evidence(conn) == []


def test_a_note_that_cannot_be_classified_never_sinks_the_pack(tmp_path, monkeypatch):
    # Losing the note costs him a challenge round; failing the run costs him the pack.
    async def fake_run(input_, conn, output_root, job_id, app_id, stop_after_scoring=False):
        dbmod.update_application(conn, app_id, status="ready")
    monkeypatch.setattr(app_module, "run_ondemand", fake_run)

    async def boom(text, ad_context=""):
        raise RuntimeError("classifier exploded")
    monkeypatch.setattr(app_module, "split_evidence", boom)

    app = create_app(tmp_path / "t.db", tmp_path / "out")
    conn = dbmod.connect(tmp_path / "t.db")
    with TestClient(app) as client:
        app_id = client.post("/api/packs",
                             json={"input": "ad", "note": "something"}).json()["application_id"]
        assert _wait_for(lambda: dbmod.get_application(conn, app_id)["status"] == "ready")


def test_a_batch_note_applies_to_every_entry(tmp_path, monkeypatch):
    async def fake_run(input_, conn, output_root, job_id, app_id, stop_after_scoring=False):
        dbmod.update_application(conn, app_id, status="ready")
    monkeypatch.setattr(app_module, "run_ondemand", fake_run)

    async def split(text, ad_context=""):
        return [{"text": text, "scope": "job"}]
    monkeypatch.setattr(app_module, "split_evidence", split)

    app = create_app(tmp_path / "t.db", tmp_path / "out")
    conn = dbmod.connect(tmp_path / "t.db")
    with TestClient(app) as client:
        ids = client.post("/api/packs", json={
            "inputs": ["https://a.example/1", "https://b.example/2"],
            "note": "both of these are remote",
        }).json()["application_ids"]
        assert _wait_for(
            lambda: all(dbmod.get_application(conn, i)["status"] == "ready" for i in ids))

    for i in ids:
        assert dbmod.evidence_for_application(conn, i) == ["both of these are remote"]


# --- two stages: score first, build the pack only when he asks --------------

def test_submitting_scores_and_stops_without_building_a_pack(tmp_path, monkeypatch):
    # A full pack is roughly a dozen model calls. Scoring is three. Spending the dozen
    # before he has decided the job is worth pursuing is the waste this removes.
    seen = {}

    async def fake_run(url_or_text, conn, output_root, job_id, app_id, stop_after_scoring=False):
        seen["stop_after_scoring"] = stop_after_scoring
        dbmod.save_analysis(conn, job_id, '{"title": "Head of AI"}', '{"score": 71}')
        dbmod.set_job_state(conn, job_id, "analyzed")
        dbmod.update_application(conn, app_id, status="scored")
        return app_id
    monkeypatch.setattr(app_module, "run_ondemand", fake_run)

    app = create_app(tmp_path / "t.db", tmp_path / "out")
    conn = dbmod.connect(tmp_path / "t.db")
    with TestClient(app) as client:
        app_id = client.post("/api/packs", json={"input": "https://a.example/1"}).json()["application_id"]
        assert _wait_for(lambda: dbmod.get_application(conn, app_id)["status"] == "scored")

    assert seen["stop_after_scoring"] is True
    row = dbmod.get_application(conn, app_id)
    assert row["cv_path"] is None and row["cover_letter"] is None


def test_a_scored_job_appears_on_the_same_list_as_an_automated_run(tmp_path, monkeypatch):
    # One list, one decision, whichever route the job arrived by.
    async def fake_run(url_or_text, conn, output_root, job_id, app_id, stop_after_scoring=False):
        dbmod.save_analysis(conn, job_id, '{"title": "Head of AI"}', '{"score": 71}')
        dbmod.set_job_state(conn, job_id, "analyzed")
        dbmod.update_application(conn, app_id, status="scored")
        return app_id
    monkeypatch.setattr(app_module, "run_ondemand", fake_run)

    app = create_app(tmp_path / "t.db", tmp_path / "out")
    conn = dbmod.connect(tmp_path / "t.db")
    with TestClient(app) as client:
        app_id = client.post("/api/packs", json={"input": "https://a.example/1"}).json()["application_id"]
        assert _wait_for(lambda: dbmod.get_application(conn, app_id)["status"] == "scored")
        scored = client.get("/api/jobs/scored").json()

    assert len(scored) == 1
    assert scored[0]["application_id"] == app_id
    assert scored[0]["application_status"] == "scored"


def test_asking_for_the_pack_builds_it_and_reuses_the_application(tmp_path, monkeypatch):
    async def fake_run(url_or_text, conn, output_root, job_id, app_id, stop_after_scoring=False):
        dbmod.save_analysis(conn, job_id, '{"title": "Head of AI"}', '{"score": 71}')
        dbmod.set_job_state(conn, job_id, "analyzed")
        dbmod.update_application(conn, app_id, status="scored")
        return app_id

    async def fake_rerun(conn, output_root, job_id, app_id, final_status_map=None, rescore=True):
        dbmod.update_application(conn, app_id, status="ready", cover_letter="Dear C")
        return app_id
    monkeypatch.setattr(app_module, "run_ondemand", fake_run)
    monkeypatch.setattr(app_module, "rerun_ondemand", fake_rerun)

    app = create_app(tmp_path / "t.db", tmp_path / "out")
    conn = dbmod.connect(tmp_path / "t.db")
    with TestClient(app) as client:
        app_id = client.post("/api/packs", json={"input": "https://a.example/1"}).json()["application_id"]
        assert _wait_for(lambda: dbmod.get_application(conn, app_id)["status"] == "scored")
        job_id = dbmod.get_application(conn, app_id)["job_id"]

        r = client.post(f"/api/jobs/{job_id}/pack")
        assert r.status_code == 200
        assert r.json()["application_id"] == app_id  # reused, not a second application
        assert _wait_for(lambda: dbmod.get_application(conn, app_id)["status"] == "ready")

    assert conn.execute("SELECT COUNT(*) c FROM applications").fetchone()["c"] == 1


def test_asking_for_the_pack_on_an_autorun_job_opens_an_application(tmp_path, monkeypatch):
    async def fake_rerun(conn, output_root, job_id, app_id, final_status_map=None, rescore=True):
        status = (final_status_map or {}).get("ready", "ready")
        dbmod.update_application(conn, app_id, status=status)
        return app_id
    monkeypatch.setattr(app_module, "rerun_ondemand", fake_rerun)

    app = create_app(tmp_path / "t.db", tmp_path / "out")
    conn = dbmod.connect(tmp_path / "t.db")
    jid, _ = dbmod.upsert_job(conn, dedupe_key="run-found", title="Head of AI", company="Acme",
                              location="London", source="adzuna", apply_url="", description="d")
    dbmod.save_analysis(conn, jid, "{}", '{"score": 62}')
    dbmod.set_job_state(conn, jid, "analyzed")

    with TestClient(app) as client:
        r = client.post(f"/api/jobs/{jid}/pack")
        assert r.status_code == 200
        app_id = r.json()["application_id"]
        # An autorun job's pack belongs on the Queued tab, not on "ready".
        assert _wait_for(lambda: dbmod.get_application(conn, app_id)["status"] == "queued")


def test_a_note_given_at_pack_time_reaches_the_pack(tmp_path, monkeypatch):
    async def fake_rerun(conn, output_root, job_id, app_id, final_status_map=None, rescore=True):
        dbmod.update_application(conn, app_id, status="ready")
        return app_id
    monkeypatch.setattr(app_module, "rerun_ondemand", fake_rerun)

    async def split(text, ad_context=""):
        return [{"text": text, "scope": "job"}]
    monkeypatch.setattr(app_module, "split_evidence", split)

    app = create_app(tmp_path / "t.db", tmp_path / "out")
    conn = dbmod.connect(tmp_path / "t.db")
    jid, _ = dbmod.upsert_job(conn, dedupe_key="k", title="Head of AI", company="Acme",
                              location="London", source="ondemand", apply_url="", description="d")
    dbmod.save_analysis(conn, jid, "{}", '{"score": 62}')
    app_id = dbmod.create_application(conn, jid, "scored")

    with TestClient(app) as client:
        r = client.post(f"/api/applications/{app_id}/pack",
                        json={"note": "their careers page says remote"})
        assert r.status_code == 200
        assert _wait_for(lambda: dbmod.get_application(conn, app_id)["status"] == "ready")

    assert dbmod.evidence_for_application(conn, app_id) == ["their careers page says remote"]


@pytest.mark.parametrize("body", [None, {}, {"note": None}, {"note": "   "}])
def test_a_pack_starts_when_he_leaves_the_note_box_empty(tmp_path, monkeypatch, body):
    # The front end sends {note: undefined}, which reaches FastAPI as {} and builds a
    # PackNoteRequest whose note is None. That shape used to 500 on every pack he
    # started without typing anything, which is most of them.
    async def fake_rerun(*a, **k):
        return None
    monkeypatch.setattr(app_module, "rerun_ondemand", fake_rerun)

    app = create_app(tmp_path / "t.db", tmp_path / "out")
    conn = dbmod.connect(tmp_path / "t.db")
    jid, _ = dbmod.upsert_job(conn, dedupe_key="k", title="Head of AI", company="NVIDIA",
                              location="London", source="ondemand", apply_url="", description="d")
    dbmod.save_analysis(conn, jid, "{}", '{"score": 62}')
    app_id = dbmod.create_application(conn, jid, "scored")

    with TestClient(app) as client:
        kwargs = {} if body is None else {"json": body}
        assert client.post(f"/api/applications/{app_id}/pack", **kwargs).status_code == 200
        assert client.post(f"/api/jobs/{jid}/pack", **kwargs).status_code in (200, 409)


def test_asking_for_a_pack_on_an_unknown_job_is_a_404(tmp_path):
    app = create_app(tmp_path / "t.db", tmp_path / "out")
    assert TestClient(app).post("/api/jobs/999/pack").status_code == 404


def test_a_pack_already_running_refuses_a_second_request(tmp_path):
    app = create_app(tmp_path / "t.db", tmp_path / "out")
    conn = dbmod.connect(tmp_path / "t.db")
    jid, _ = dbmod.upsert_job(conn, dedupe_key="k", title="T", company="C", location="L",
                              source="ondemand", apply_url="", description="d")
    dbmod.save_analysis(conn, jid, "{}", "{}")
    app_id = dbmod.create_application(conn, jid, "generating")
    assert TestClient(app).post(f"/api/applications/{app_id}/pack").status_code == 409


def test_building_a_pack_without_a_note_does_not_pay_to_rescore(tmp_path, monkeypatch):
    # Scoring is a whole call, and a call costs roughly thirty thousand tokens of
    # scaffolding whatever is in it. With no new note the inputs are identical to the
    # pass that produced the score already on the card.
    seen = {}

    async def fake_rerun(conn, output_root, job_id, app_id, final_status_map=None, rescore=True):
        seen["rescore"] = rescore
        dbmod.update_application(conn, app_id, status="ready")
        return app_id
    monkeypatch.setattr(app_module, "rerun_ondemand", fake_rerun)

    app = create_app(tmp_path / "t.db", tmp_path / "out")
    conn = dbmod.connect(tmp_path / "t.db")
    jid, _ = dbmod.upsert_job(conn, dedupe_key="k", title="T", company="C", location="L",
                              source="ondemand", apply_url="", description="d")
    dbmod.save_analysis(conn, jid, "{}", '{"score": 62}')
    app_id = dbmod.create_application(conn, jid, "scored")

    with TestClient(app) as client:
        client.post(f"/api/applications/{app_id}/pack")
        assert _wait_for(lambda: dbmod.get_application(conn, app_id)["status"] == "ready")
    assert seen["rescore"] is False


def test_a_note_at_pack_time_does_pay_to_rescore(tmp_path, monkeypatch):
    # He has just told it something, so the number on the card is out of date.
    seen = {}

    async def fake_rerun(conn, output_root, job_id, app_id, final_status_map=None, rescore=True):
        seen["rescore"] = rescore
        dbmod.update_application(conn, app_id, status="ready")
        return app_id
    monkeypatch.setattr(app_module, "rerun_ondemand", fake_rerun)

    async def split(text, ad_context=""):
        return [{"text": text, "scope": "job"}]
    monkeypatch.setattr(app_module, "split_evidence", split)

    app = create_app(tmp_path / "t.db", tmp_path / "out")
    conn = dbmod.connect(tmp_path / "t.db")
    jid, _ = dbmod.upsert_job(conn, dedupe_key="k", title="T", company="C", location="L",
                              source="ondemand", apply_url="", description="d")
    dbmod.save_analysis(conn, jid, "{}", '{"score": 62}')
    app_id = dbmod.create_application(conn, jid, "scored")

    with TestClient(app) as client:
        client.post(f"/api/applications/{app_id}/pack", json={"note": "their site says remote"})
        assert _wait_for(lambda: dbmod.get_application(conn, app_id)["status"] == "ready")
    assert seen["rescore"] is True
