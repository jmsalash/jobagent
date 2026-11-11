import asyncio
import json
import time

import pytest
from fastapi.testclient import TestClient
from jobagent import db as dbmod
from jobagent.web import app as app_module
from jobagent.web.app import create_app

# Every test in this file may POST /challenge, which also spawns background master-CV
# proposal generation (Task 6). That is now safe by construction: the suite-wide
# `_no_real_masters_dir` autouse fixture in tests/conftest.py points MASTERS_DIR at an
# empty scratch dir for every test unless a test overrides it itself, so
# propose_master_edits short-circuits before calling out. A file-local copy of that
# guard used to live here; removed once the global one was proven to cover it (see
# task-6-report.md).


def _wait_for(predicate, timeout=5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return False


@pytest.fixture
def env(tmp_path, monkeypatch):
    async def fake_rerun(conn, output_root, job_id, app_id, final_status_map=None, rescore=True):
        dbmod.update_application(conn, app_id, status="ready")
        return app_id
    monkeypatch.setattr(app_module, "rerun_ondemand", fake_rerun)
    app = create_app(tmp_path / "t.db", tmp_path / "out")
    conn = dbmod.connect(tmp_path / "t.db")
    with TestClient(app) as client:
        yield client, conn


def _application(conn, status="ready", source="ondemand", dedupe_key="k1"):
    jid, _ = dbmod.upsert_job(conn, dedupe_key=dedupe_key, title="Head of AI",
                              company="Acme", location="London", source=source,
                              apply_url="", description="d")
    dbmod.save_analysis(conn, jid, json.dumps({"title": "Head of AI"}), json.dumps({"score": 34}))
    return jid, dbmod.create_application(conn, jid, status)


async def _fake_rerun_respecting_map(conn, output_root, job_id, app_id, final_status_map=None, rescore=True):
    """Stand-in for the real rerun_ondemand/generate_pack chain: applies the
    same final_status_map remapping generate_pack does, so tests can assert
    on the map the endpoint actually computed and passed down."""
    status = (final_status_map or {}).get("ready", "ready")
    dbmod.update_application(conn, app_id, status=status)
    return app_id


def test_challenge_stores_evidence_and_flips_to_generating(env):
    client, conn = env
    _jid, app_id = _application(conn)
    r = client.post(f"/api/applications/{app_id}/challenge",
                    json={"text": "ROS/Gazebo and CARLA/IsaacSim simulation experience"})
    assert r.status_code == 200
    assert r.json()["status"] == "regenerating"
    # status is flipped synchronously, before the background re-run task is even
    # scheduled -- guaranteed true by the time the response comes back.
    assert dbmod.get_application(conn, app_id)["status"] == "generating"
    evidence = dbmod.list_evidence(conn)
    assert len(evidence) == 1
    assert evidence[0]["text"] == "ROS/Gazebo and CARLA/IsaacSim simulation experience"
    assert evidence[0]["application_id"] == app_id


def test_challenge_404_for_missing_application(env):
    client, _conn = env
    r = client.post("/api/applications/999/challenge", json={"text": "some evidence"})
    assert r.status_code == 404


def test_challenge_400_for_blank_text(env):
    client, conn = env
    _jid, app_id = _application(conn)
    assert client.post(f"/api/applications/{app_id}/challenge",
                       json={"text": "   "}).status_code == 400
    assert client.post(f"/api/applications/{app_id}/challenge", json={}).status_code == 400
    assert dbmod.list_evidence(conn) == []


def test_challenge_eventually_regenerates_pack(env):
    client, conn = env
    _jid, app_id = _application(conn)
    client.post(f"/api/applications/{app_id}/challenge", json={"text": "evidence"})
    ok = _wait_for(lambda: dbmod.get_application(conn, app_id)["status"] == "ready")
    assert ok, dbmod.get_application(conn, app_id)["status"]


def test_challenge_failure_marks_row_failed(tmp_path, monkeypatch):
    async def boom(conn, output_root, job_id, app_id, final_status_map=None, rescore=True):
        raise RuntimeError("disk on fire")
    monkeypatch.setattr(app_module, "rerun_ondemand", boom)
    app = create_app(tmp_path / "t.db", tmp_path / "out")
    conn = dbmod.connect(tmp_path / "t.db")
    with TestClient(app) as client:
        _jid, app_id = _application(conn)
        r = client.post(f"/api/applications/{app_id}/challenge", json={"text": "evidence"})
        assert r.status_code == 200
        ok = _wait_for(lambda: dbmod.get_application(conn, app_id)["status"] == "failed")
        assert ok
        row = dbmod.get_application(conn, app_id)
        assert "unexpected error" in row["error"]


def test_evidence_list_and_delete(tmp_path):
    app = create_app(tmp_path / "t.db", tmp_path / "out")
    conn = dbmod.connect(tmp_path / "t.db")
    client = TestClient(app)
    eid = dbmod.add_evidence(conn, "some fact")
    r = client.get("/api/evidence")
    assert r.status_code == 200
    body = r.json()
    assert len(body) == 1 and body[0]["id"] == eid and body[0]["text"] == "some fact"

    r2 = client.delete(f"/api/evidence/{eid}")
    assert r2.status_code == 204
    assert client.get("/api/evidence").json() == []


def test_challenge_queued_autorun_row_returns_to_queued(tmp_path, monkeypatch):
    # Bug: a challenge re-run on an application that reached the queue via
    # autorun (job source is an adapter name, not "ondemand") must not
    # silently reclassify it to "ready" on success.
    monkeypatch.setattr(app_module, "rerun_ondemand", _fake_rerun_respecting_map)
    app = create_app(tmp_path / "t.db", tmp_path / "out")
    conn = dbmod.connect(tmp_path / "t.db")
    with TestClient(app) as client:
        _jid, app_id = _application(conn, status="queued", source="adzuna")
        r = client.post(f"/api/applications/{app_id}/challenge", json={"text": "evidence"})
        assert r.status_code == 200
        ok = _wait_for(lambda: dbmod.get_application(conn, app_id)["status"] == "queued")
        assert ok, dbmod.get_application(conn, app_id)["status"]


def test_challenge_ready_ondemand_row_stays_ready(tmp_path, monkeypatch):
    monkeypatch.setattr(app_module, "rerun_ondemand", _fake_rerun_respecting_map)
    app = create_app(tmp_path / "t.db", tmp_path / "out")
    conn = dbmod.connect(tmp_path / "t.db")
    with TestClient(app) as client:
        _jid, app_id = _application(conn, status="ready", source="ondemand")
        r = client.post(f"/api/applications/{app_id}/challenge", json={"text": "evidence"})
        assert r.status_code == 200
        ok = _wait_for(lambda: dbmod.get_application(conn, app_id)["status"] == "ready")
        assert ok, dbmod.get_application(conn, app_id)["status"]


def test_challenge_409_when_already_generating(env):
    client, conn = env
    _jid, app_id = _application(conn, status="generating")
    r = client.post(f"/api/applications/{app_id}/challenge", json={"text": "evidence"})
    assert r.status_code == 409
    assert "already regenerating" in r.json()["detail"]
    # Row must not be disturbed: still generating, not overwritten.
    assert dbmod.get_application(conn, app_id)["status"] == "generating"


def test_challenge_409_when_pending(env):
    client, conn = env
    _jid, app_id = _application(conn, status="pending")
    r = client.post(f"/api/applications/{app_id}/challenge", json={"text": "evidence"})
    assert r.status_code == 409
    assert dbmod.get_application(conn, app_id)["status"] == "pending"


def test_challenge_splits_and_scopes_what_he_wrote(env, monkeypatch):
    # He challenges one pack, so his message mixes a durable fact with a remark about
    # that one ad. The remark must not become something the system believes generally.
    client, conn = env

    async def split(text, ad_context=""):
        return [
            {"text": "At Contoso Labs I used ROS and Gazebo", "scope": "career"},
            {"text": "their careers page says this role is remote", "scope": "job"},
        ]
    monkeypatch.setattr(app_module, "split_evidence", split)

    _jid, app_id = _application(conn)
    r = client.post(f"/api/applications/{app_id}/challenge",
                    json={"text": "ROS and Gazebo at Contoso Labs, and their page says remote"})
    assert r.status_code == 200
    assert [c["scope"] for c in r.json()["claims"]] == ["career", "job"]
    assert dbmod.career_evidence(conn) == ["At Contoso Labs I used ROS and Gazebo"]
    assert "their careers page says this role is remote" in dbmod.evidence_for_application(
        conn, app_id)
    # Both rows belong to the application he was challenging, so the Profiles panel can
    # say which ad the job-scoped one came from.
    assert {e["application_id"] for e in dbmod.list_evidence(conn)} == {app_id}


def test_challenge_ad_context_is_passed_to_the_classifier(env, monkeypatch):
    client, conn = env
    seen = {}

    async def split(text, ad_context=""):
        seen["ad_context"] = ad_context
        return [{"text": text, "scope": "job"}]
    monkeypatch.setattr(app_module, "split_evidence", split)

    _jid, app_id = _application(conn)
    client.post(f"/api/applications/{app_id}/challenge", json={"text": "it says remote"})
    assert seen["ad_context"] == "Head of AI at Acme"


def test_evidence_scope_can_be_corrected_over_the_api(tmp_path):
    app = create_app(tmp_path / "t.db", tmp_path / "out")
    conn = dbmod.connect(tmp_path / "t.db")
    client = TestClient(app)
    _jid, app_id = _application(conn)
    eid = dbmod.add_evidence(conn, "I have point cloud experience",
                             application_id=app_id, scope="job")

    assert client.patch(f"/api/evidence/{eid}", json={"scope": "career"}).status_code == 204
    assert dbmod.career_evidence(conn) == ["I have point cloud experience"]
    assert client.patch(f"/api/evidence/{eid}", json={"scope": "nonsense"}).status_code == 400


def test_a_standing_fact_cannot_be_narrowed_to_one_job(tmp_path):
    # It was never entered against an application, so there is no job to narrow it to;
    # doing it anyway would leave a row nothing can read.
    app = create_app(tmp_path / "t.db", tmp_path / "out")
    conn = dbmod.connect(tmp_path / "t.db")
    client = TestClient(app)
    eid = dbmod.add_evidence(conn, "a standing fact")
    r = client.patch(f"/api/evidence/{eid}", json={"scope": "job"})
    assert r.status_code == 400
    assert dbmod.career_evidence(conn) == ["a standing fact"]


def test_regenerate_reruns_without_new_evidence(env):
    # A pack that failed for a reason unrelated to its content (a crashed model call, an
    # export that could not run) must be retryable without inventing something to say.
    client, conn = env
    _jid, app_id = _application(conn, status="analysis_failed")
    dbmod.update_application(conn, app_id, error="LLM call failed after retry")
    r = client.post(f"/api/applications/{app_id}/regenerate")
    assert r.status_code == 200
    assert _wait_for(lambda: dbmod.get_application(conn, app_id)["status"] == "ready")
    assert dbmod.list_evidence(conn) == []
    assert dbmod.get_application(conn, app_id)["error"] in ("", None)


def test_regenerate_refuses_a_row_already_running(env):
    client, conn = env
    _jid, app_id = _application(conn, status="generating")
    assert client.post(f"/api/applications/{app_id}/regenerate").status_code == 409
    assert dbmod.get_application(conn, app_id)["status"] == "generating"


def test_regenerate_refuses_a_job_with_nothing_to_read_again(env):
    client, conn = env
    jid, _ = dbmod.upsert_job(conn, dedupe_key="unanalysed", title="T", company="C",
                              location="L", source="ondemand", apply_url="", description="")
    app_id = dbmod.create_application(conn, jid, "failed")
    r = client.post(f"/api/applications/{app_id}/regenerate")
    assert r.status_code == 400


def test_regenerate_reads_an_unread_ad_again(env, monkeypatch):
    client, conn = env
    seen = []

    async def fake_run(text, *a, **k):
        seen.append(text)
    monkeypatch.setattr(app_module, "run_ondemand", fake_run)
    jid, _ = dbmod.upsert_job(conn, dedupe_key="unread", title="T", company="C",
                              location="L", source="ondemand", apply_url="", description="the ad text")
    app_id = dbmod.create_application(conn, jid, "analysis_failed")
    r = client.post(f"/api/applications/{app_id}/regenerate")
    assert r.status_code == 200 and r.json()["status"] == "pending"


def test_regenerate_404_for_missing_application(env):
    client, _conn = env
    assert client.post("/api/applications/999/regenerate").status_code == 404


def test_delete_removes_the_row_and_its_files(tmp_path):
    app = create_app(tmp_path / "t.db", tmp_path / "out")
    conn = dbmod.connect(tmp_path / "t.db")
    client = TestClient(app)
    _jid, app_id = _application(conn)
    app_dir = tmp_path / "out" / str(app_id)
    app_dir.mkdir(parents=True)
    (app_dir / "Alex Example - CV - Acme Head of AI.docx").write_bytes(b"pack")

    assert client.delete(f"/api/applications/{app_id}").status_code == 204
    assert dbmod.get_application(conn, app_id) is None
    assert not app_dir.exists()


def test_delete_leaves_other_packs_files_alone(tmp_path):
    app = create_app(tmp_path / "t.db", tmp_path / "out")
    conn = dbmod.connect(tmp_path / "t.db")
    client = TestClient(app)
    _j1, keep = _application(conn, dedupe_key="k-keep")
    _j2, drop = _application(conn, dedupe_key="k-drop")
    for i in (keep, drop):
        (tmp_path / "out" / str(i)).mkdir(parents=True)
        (tmp_path / "out" / str(i) / "cv.docx").write_bytes(b"pack")

    client.delete(f"/api/applications/{drop}")

    assert (tmp_path / "out" / str(keep) / "cv.docx").exists()
    assert dbmod.get_application(conn, keep) is not None


def test_delete_refuses_a_pack_that_is_still_running(tmp_path):
    # The background task is mid-pipeline and still writing to this row; deleting it
    # would leave that task updating a row that no longer exists.
    app = create_app(tmp_path / "t.db", tmp_path / "out")
    conn = dbmod.connect(tmp_path / "t.db")
    client = TestClient(app)
    _jid, app_id = _application(conn, status="generating")
    assert client.delete(f"/api/applications/{app_id}").status_code == 409
    assert dbmod.get_application(conn, app_id) is not None


def test_delete_404_for_missing_application(tmp_path):
    app = create_app(tmp_path / "t.db", tmp_path / "out")
    assert TestClient(app).delete("/api/applications/999").status_code == 404


def test_the_ad_link_can_be_set_by_hand(tmp_path):
    # On-demand submissions before 2026-08-25 21:00 dropped the pasted link, and
    # fetch_ad strips URLs from the page text it keeps, so those rows cannot be
    # repaired from anything on disk. This is the way back.
    app = create_app(tmp_path / "t.db", tmp_path / "out")
    conn = dbmod.connect(tmp_path / "t.db")
    client = TestClient(app)
    _jid, app_id = _application(conn)
    assert dbmod.get_application(conn, app_id)["apply_url"] == ""

    r = client.patch(f"/api/applications/{app_id}",
                     json={"apply_url": "https://www.linkedin.com/jobs/view/123/"})
    assert r.status_code == 204
    assert dbmod.get_application(conn, app_id)["apply_url"] == \
        "https://www.linkedin.com/jobs/view/123/"


def test_a_bare_word_is_refused_as_an_ad_link(tmp_path):
    app = create_app(tmp_path / "t.db", tmp_path / "out")
    conn = dbmod.connect(tmp_path / "t.db")
    client = TestClient(app)
    _jid, app_id = _application(conn)
    assert client.patch(f"/api/applications/{app_id}",
                        json={"apply_url": "linkedin.com/jobs/view/123"}).status_code == 400
    assert dbmod.get_application(conn, app_id)["apply_url"] == ""


def test_setting_the_ad_link_leaves_the_rest_of_the_row_alone(tmp_path):
    app = create_app(tmp_path / "t.db", tmp_path / "out")
    conn = dbmod.connect(tmp_path / "t.db")
    client = TestClient(app)
    _jid, app_id = _application(conn, status="approved")
    dbmod.update_application(conn, app_id, notes="call them Monday")

    client.patch(f"/api/applications/{app_id}", json={"apply_url": "https://example.com/j/1"})

    row = dbmod.get_application(conn, app_id)
    assert row["status"] == "approved" and row["notes"] == "call them Monday"


def test_queue_rows_carry_the_ad_link(tmp_path):
    # He must always be able to open the ad, whatever state the pack is in.
    app = create_app(tmp_path / "t.db", tmp_path / "out")
    conn = dbmod.connect(tmp_path / "t.db")
    client = TestClient(app)
    jid, _ = dbmod.upsert_job(conn, dedupe_key="withurl", title="Head of AI", company="Acme",
                              location="London", source="ondemand",
                              apply_url="https://example.com/jobs/1", description="d")
    app_id = dbmod.create_application(conn, jid, "analysis_failed")

    row = client.get("/api/queue?status=analysis_failed").json()[0]
    assert row["apply_url"] == "https://example.com/jobs/1"
    assert client.get(f"/api/packs/{app_id}").json()["apply_url"] == "https://example.com/jobs/1"


def test_challenge_409_still_records_evidence(env):
    # The user's assertion must not be lost just because the timing was
    # unlucky: evidence is stored even when the row is already in flight.
    client, conn = env
    _jid, app_id = _application(conn, status="generating")
    r = client.post(f"/api/applications/{app_id}/challenge",
                    json={"text": "ROS/Gazebo simulation experience"})
    assert r.status_code == 409
    evidence = dbmod.list_evidence(conn)
    assert len(evidence) == 1
    assert evidence[0]["text"] == "ROS/Gazebo simulation experience"
    assert evidence[0]["application_id"] == app_id


def test_cancel_stops_a_running_pack(tmp_path, monkeypatch):
    # Each model call is real minutes and real subscription quota, so changing his mind
    # must not mean waiting the run out.
    started = asyncio.Event()

    async def hang(url_or_text, conn, output_root, job_id, app_id, stop_after_scoring=False):
        started.set()
        await asyncio.sleep(3600)
    monkeypatch.setattr(app_module, "run_ondemand", hang)

    app = create_app(tmp_path / "t.db", tmp_path / "out")
    conn = dbmod.connect(tmp_path / "t.db")
    with TestClient(app) as client:
        app_id = client.post("/api/packs", json={"input": "some ad text"}).json()["application_id"]
        assert _wait_for(lambda: dbmod.get_application(conn, app_id)["status"] == "generating")

        r = client.post(f"/api/applications/{app_id}/cancel")
        assert r.status_code == 200

        assert _wait_for(lambda: dbmod.get_application(conn, app_id)["status"] == "cancelled")
        row = dbmod.get_application(conn, app_id)
        assert "Cancelled by you" in row["error"]
        assert row["stage"] is None


def test_cancel_refuses_a_pack_that_is_not_running(env):
    client, conn = env
    _jid, app_id = _application(conn, status="ready")
    r = client.post(f"/api/applications/{app_id}/cancel")
    assert r.status_code == 400
    assert dbmod.get_application(conn, app_id)["status"] == "ready"


def test_cancel_frees_the_slot_for_the_next_pack(tmp_path, monkeypatch):
    # Cancelling has to release the concurrency semaphore, or one abandoned run would
    # permanently cost a worker.
    monkeypatch.setenv("JOBAGENT_ONDEMAND_CONCURRENCY", "1")
    running = []

    async def hang(url_or_text, conn, output_root, job_id, app_id, stop_after_scoring=False):
        running.append(app_id)
        await asyncio.sleep(3600)
    monkeypatch.setattr(app_module, "run_ondemand", hang)

    app = create_app(tmp_path / "t.db", tmp_path / "out")
    conn = dbmod.connect(tmp_path / "t.db")
    with TestClient(app) as client:
        first = client.post("/api/packs", json={"input": "ad one"}).json()["application_id"]
        second = client.post("/api/packs", json={"input": "ad two"}).json()["application_id"]
        assert _wait_for(lambda: running == [first])  # second is queued behind it

        client.post(f"/api/applications/{first}/cancel")

        assert _wait_for(lambda: second in running), "the freed slot was never taken"


def test_a_running_pack_reports_its_step_and_elapsed_time(tmp_path, monkeypatch):
    async def hang(url_or_text, conn, output_root, job_id, app_id, stop_after_scoring=False):
        dbmod.update_application(conn, app_id, stage="Scoring the fit", stage_no=3, stage_total=7)
        await asyncio.sleep(3600)
    monkeypatch.setattr(app_module, "run_ondemand", hang)

    app = create_app(tmp_path / "t.db", tmp_path / "out")
    conn = dbmod.connect(tmp_path / "t.db")
    with TestClient(app) as client:
        app_id = client.post("/api/packs", json={"input": "ad"}).json()["application_id"]
        assert _wait_for(lambda: dbmod.get_application(conn, app_id)["stage_no"] == 3)

        body = client.get(f"/api/packs/{app_id}").json()
        assert body["stage"] == "Scoring the fit"
        assert body["stage_no"] == 3 and body["stage_total"] == 7
        assert body["elapsed_seconds"] is not None and body["elapsed_seconds"] >= 0
        # Fewer than three finished packs here, so there is honestly nothing to estimate.
        assert body["typical_seconds"] is None


def test_a_finished_pack_carries_no_progress_fields(env):
    client, conn = env
    _jid, app_id = _application(conn, status="ready")
    body = client.get(f"/api/packs/{app_id}").json()
    assert "elapsed_seconds" not in body and "typical_seconds" not in body


def test_a_career_fact_can_be_added_without_challenging_a_pack(tmp_path, monkeypatch):
    # Until now the only way in was the Challenge box on a queue card, so a fact about
    # his background could only be entered while arguing about one specific ad, and was
    # then scoped to that ad. That is how his computer vision and simulation evidence
    # ended up attached to applications and vanished when he deleted them.
    async def split(text, ad_context=""):
        return [{"text": "I used ROS and Gazebo at Northwind Robotics", "scope": "job"},
                {"text": "I used CARLA and IsaacSim in the PhD", "scope": "career"}]
    monkeypatch.setattr(app_module, "split_evidence", split)

    app = create_app(tmp_path / "t.db", tmp_path / "out")
    conn = dbmod.connect(tmp_path / "t.db")
    with TestClient(app) as client:
        r = client.post("/api/evidence", json={"text": "ROS/Gazebo at Northwind Robotics, CARLA in the PhD"})
        assert r.status_code == 200
        assert len(r.json()["claims"]) == 2

    # No ad is in view here, so nothing entered on this route can be about one: the
    # classifier's "job" label has no application to attach to and would be unreadable.
    assert dbmod.career_evidence(conn) == [
        "I used ROS and Gazebo at Northwind Robotics", "I used CARLA and IsaacSim in the PhD"]
    assert all(e["application_id"] is None for e in dbmod.list_evidence(conn))


def test_adding_blank_evidence_is_refused(tmp_path):
    app = create_app(tmp_path / "t.db", tmp_path / "out")
    client = TestClient(app)
    assert client.post("/api/evidence", json={"text": "   "}).status_code == 400
    assert client.post("/api/evidence", json={}).status_code == 400


def test_an_archived_note_reaches_no_scoring_but_is_still_listed(tmp_path):
    app = create_app(tmp_path / "t.db", tmp_path / "out")
    conn = dbmod.connect(tmp_path / "t.db")
    client = TestClient(app)
    _jid, app_id = _application(conn)
    dbmod.add_evidence(conn, "their site says this one is remote",
                       application_id=app_id, scope="job")

    client.delete(f"/api/applications/{app_id}")

    listed = client.get("/api/evidence").json()
    assert [e["scope"] for e in listed] == ["archived"]
    assert dbmod.career_evidence(conn) == []


# --- the career record over the API -----------------------------------------

def _career_client(tmp_path, monkeypatch):
    from jobagent.core import career as career_mod
    path = tmp_path / "career.md"
    path.write_text("# Career record\n\n### Northwind Robotics\n- Object detection.\n" * 6,
                    encoding="utf8")
    monkeypatch.setattr(career_mod, "CAREER_PATH", path)
    app = create_app(tmp_path / "t.db", tmp_path / "out")
    return TestClient(app), path


def test_the_record_can_be_read_and_replaced(tmp_path, monkeypatch):
    client, path = _career_client(tmp_path, monkeypatch)
    assert "Northwind Robotics" in client.get("/api/career").json()["text"]

    assert client.put("/api/career", json={"text": "# Career record\n\n### New\n"}).status_code == 204
    assert path.read_text().strip() == "# Career record\n\n### New"


def test_a_page_with_a_stale_copy_cannot_save_over_newer_changes(tmp_path, monkeypatch):
    # A My career tab left open since the night before saved its old copy over a
    # morning of changes. The page now says what it loaded; a mismatch is refused.
    client, path = _career_client(tmp_path, monkeypatch)
    loaded = client.get("/api/career").json()["text"]
    path.write_text(loaded + "\n- Added this morning.\n", encoding="utf8")
    r = client.put("/api/career", json={"text": "# Career record\n\n### Old copy\n", "based_on": loaded})
    assert r.status_code == 409 and "Added this morning." in path.read_text()
    fresh = client.get("/api/career").json()["text"]
    assert client.put("/api/career", json={"text": fresh + "\n- Mine.\n", "based_on": fresh}).status_code == 204


def test_the_record_cannot_be_emptied_or_em_dashed(tmp_path, monkeypatch):
    client, path = _career_client(tmp_path, monkeypatch)
    before = path.read_text()

    assert client.put("/api/career", json={"text": "   "}).status_code == 400
    assert client.put("/api/career", json={"text": "he worked — there"}).status_code == 400
    assert path.read_text() == before


def test_working_something_in_proposes_without_saving(tmp_path, monkeypatch):
    # The record is what every CV is generated from, so an automatic edit to it would be
    # invisible until a CV came out wrong. Nothing lands until he has seen the text.
    from jobagent.web import app as app_module
    client, path = _career_client(tmp_path, monkeypatch)
    before = path.read_text()

    async def fake_add(current, addition):
        return current + "\n- Also used CoppeliaSim.\n"
    monkeypatch.setattr(app_module, "apply_career_addition", fake_add)

    r = client.post("/api/career/add", json={"text": "I used V-REP at Northwind Robotics"})
    assert r.status_code == 200
    assert "CoppeliaSim" in r.json()["proposed"]
    assert r.json()["current"] == before
    assert path.read_text() == before, "nothing may be written until he saves it"


def test_a_refused_addition_returns_the_reason(tmp_path, monkeypatch):
    from jobagent.web import app as app_module
    client, path = _career_client(tmp_path, monkeypatch)

    async def refuse(current, addition):
        raise ValueError("the proposed record is much shorter than the current one")
    monkeypatch.setattr(app_module, "apply_career_addition", refuse)

    r = client.post("/api/career/add", json={"text": "something"})
    assert r.status_code == 400
    assert "much shorter" in r.json()["detail"]


def test_a_blank_addition_is_refused(tmp_path, monkeypatch):
    client, _path = _career_client(tmp_path, monkeypatch)
    assert client.post("/api/career/add", json={"text": "  "}).status_code == 400


def test_saying_it_once_proposes_the_change_to_the_record(tmp_path, monkeypatch):
    # The loop he asked for: say a thing while arguing with a critic, then accept or
    # reject one change to the record. No second trip to say it again.
    from jobagent.core import career as career_mod
    from jobagent.web import app as app_module

    async def split(text, ad_context=""):
        return [{"text": "At Northwind Robotics I did 6 DoF pose estimation", "scope": "career"},
                {"text": "their site says this one is remote", "scope": "job"}]
    monkeypatch.setattr(app_module, "split_evidence", split)

    async def fake_rerun(conn, output_root, job_id, app_id, final_status_map=None, rescore=True):
        dbmod.update_application(conn, app_id, status="ready")
        return app_id
    monkeypatch.setattr(app_module, "rerun_ondemand", fake_rerun)

    async def fake_add(current, addition):
        assert "6 DoF pose estimation" in addition
        assert "remote" not in addition, "a remark about one ad is not a career fact"
        return current + "- 6 DoF pose estimation of objects.\n"
    monkeypatch.setattr(app_module, "apply_career_addition", fake_add)

    path = tmp_path / "career.md"
    path.write_text("# Career record\n\n### Northwind Robotics\n- Object detection.\n" * 6,
                    encoding="utf8")
    monkeypatch.setattr(career_mod, "CAREER_PATH", path)
    before = path.read_text()

    app = create_app(tmp_path / "t.db", tmp_path / "out")
    conn = dbmod.connect(tmp_path / "t.db")
    with TestClient(app) as client:
        _jid, app_id = _application(conn)
        client.post(f"/api/applications/{app_id}/challenge", json={"text": "pose estimation"})

        assert _wait_for(lambda: dbmod.get_career_proposal(conn) is not None)
        r = client.get("/api/career/pending").json()
        assert [c["text"] for c in r["claims"]] == ["At Northwind Robotics I did 6 DoF pose estimation"]
        assert "6 DoF pose estimation of objects" in r["proposal"]["proposed"]
        assert path.read_text() == before, "nothing is written until he accepts"

        assert client.post("/api/career/proposal/accept").status_code == 204

    assert "6 DoF pose estimation of objects" in path.read_text()
    assert dbmod.pending_record_claims(conn) == []
    assert dbmod.get_career_proposal(conn) is None


def test_rejecting_keeps_the_fact_everywhere_except_the_record(tmp_path, monkeypatch):
    # Leaving something out of the permanent record is not the same as saying he did not
    # do it. It still reaches every score, every critique and every CV.
    from jobagent.core import career as career_mod
    from jobagent.web import app as app_module

    async def fake_add(current, addition):
        return current + "- something new.\n"
    monkeypatch.setattr(app_module, "apply_career_addition", fake_add)

    path = tmp_path / "career.md"
    path.write_text("# Career record\n" * 8, encoding="utf8")
    monkeypatch.setattr(career_mod, "CAREER_PATH", path)
    before = path.read_text()

    app = create_app(tmp_path / "t.db", tmp_path / "out")
    conn = dbmod.connect(tmp_path / "t.db")
    with TestClient(app) as client:
        async def split(text, ad_context=""):
            return [{"text": "I used CoppeliaSim at Northwind Robotics", "scope": "career"}]
        monkeypatch.setattr(app_module, "split_evidence", split)
        client.post("/api/evidence", json={"text": "I used CoppeliaSim at Northwind Robotics"})
        assert _wait_for(lambda: dbmod.get_career_proposal(conn) is not None)

        assert client.post("/api/career/proposal/reject").status_code == 204

    assert path.read_text() == before
    assert dbmod.pending_record_claims(conn) == []          # it stops asking
    assert dbmod.get_career_proposal(conn) is None
    assert dbmod.career_evidence(conn) == ["I used CoppeliaSim at Northwind Robotics"]  # still counts


def test_a_second_fact_supersedes_the_pending_proposal(tmp_path, monkeypatch):
    # Two proposals against the same starting text would discard each other's work when
    # both were accepted, so a new fact rebuilds the one pending proposal from everything.
    from jobagent.core import career as career_mod
    from jobagent.web import app as app_module

    seen = []

    async def fake_add(current, addition):
        seen.append(addition)
        return current + "- folded.\n"
    monkeypatch.setattr(app_module, "apply_career_addition", fake_add)

    path = tmp_path / "career.md"
    path.write_text("# Career record\n" * 8, encoding="utf8")
    monkeypatch.setattr(career_mod, "CAREER_PATH", path)

    app = create_app(tmp_path / "t.db", tmp_path / "out")
    conn = dbmod.connect(tmp_path / "t.db")
    with TestClient(app) as client:
        async def split_one(text, ad_context=""):
            return [{"text": "fact one", "scope": "career"}]
        monkeypatch.setattr(app_module, "split_evidence", split_one)
        client.post("/api/evidence", json={"text": "fact one"})
        assert _wait_for(lambda: dbmod.get_career_proposal(conn) is not None)

        async def split_two(text, ad_context=""):
            return [{"text": "fact two", "scope": "career"}]
        monkeypatch.setattr(app_module, "split_evidence", split_two)
        client.post("/api/evidence", json={"text": "fact two"})
        assert _wait_for(lambda: len(dbmod.get_career_proposal(conn)["claim_ids"]) == 2)

    assert conn.execute(
        "SELECT COUNT(*) c FROM career_proposals WHERE status = 'proposed'").fetchone()["c"] == 1
    assert "fact one" in seen[-1] and "fact two" in seen[-1]


def test_a_proposal_that_cannot_be_built_says_so_and_can_be_retried(tmp_path, monkeypatch):
    from jobagent.core import career as career_mod
    from jobagent.web import app as app_module

    path = tmp_path / "career.md"
    path.write_text("# Career record\n" * 8, encoding="utf8")
    monkeypatch.setattr(career_mod, "CAREER_PATH", path)

    async def boom(current, addition):
        raise ValueError("the proposed record is much shorter than the current one")
    monkeypatch.setattr(app_module, "apply_career_addition", boom)

    async def split(text, ad_context=""):
        return [{"text": "a fact", "scope": "career"}]
    monkeypatch.setattr(app_module, "split_evidence", split)

    app = create_app(tmp_path / "t.db", tmp_path / "out")
    conn = dbmod.connect(tmp_path / "t.db")
    with TestClient(app) as client:
        client.post("/api/evidence", json={"text": "a fact"})
        assert _wait_for(lambda: dbmod.get_career_proposal(conn) is not None)
        proposal = client.get("/api/career/pending").json()["proposal"]
        assert "much shorter" in proposal["error"]
        assert not proposal["proposed"]

        # It cannot be accepted while it is broken, and the record is untouched.
        assert client.post("/api/career/proposal/accept").status_code == 400
        assert client.post("/api/career/proposal/retry").status_code == 202

    assert dbmod.pending_record_claims(conn), "the fact stays queued through a failure"


def test_accepting_with_nothing_proposed_is_a_404(tmp_path, monkeypatch):
    from jobagent.core import career as career_mod
    path = tmp_path / "career.md"
    path.write_text("# Career record\n" * 8, encoding="utf8")
    monkeypatch.setattr(career_mod, "CAREER_PATH", path)
    client = TestClient(create_app(tmp_path / "t.db", tmp_path / "out"))
    assert client.post("/api/career/proposal/accept").status_code == 404
    assert client.post("/api/career/proposal/reject").status_code == 404


def test_the_proposal_is_served_as_the_lines_it_adds(tmp_path, monkeypatch):
    # Approving a change to the golden source should mean reading the change, not reading
    # a fifteen thousand character file and trusting that only the right part moved.
    from jobagent.core import career as career_mod
    from jobagent.web import app as app_module

    path = tmp_path / "career.md"
    path.write_text("# Career record\n\n### Northwind Robotics\n- Object detection.\n" * 6,
                    encoding="utf8")
    monkeypatch.setattr(career_mod, "CAREER_PATH", path)

    async def fake_add(current, addition):
        return current + "- 6 DoF pose estimation of objects.\n"
    monkeypatch.setattr(app_module, "apply_career_addition", fake_add)

    async def split(text, ad_context=""):
        return [{"text": "6 DoF pose estimation at Northwind Robotics", "scope": "career"}]
    monkeypatch.setattr(app_module, "split_evidence", split)

    app = create_app(tmp_path / "t.db", tmp_path / "out")
    conn = dbmod.connect(tmp_path / "t.db")
    with TestClient(app) as client:
        client.post("/api/evidence", json={"text": "6 DoF pose estimation at Northwind Robotics"})
        assert _wait_for(lambda: dbmod.get_career_proposal(conn) is not None)
        proposal = client.get("/api/career/pending").json()["proposal"]

    assert proposal["diff"]["added"] == ["- 6 DoF pose estimation of objects."]
    assert proposal["diff"]["removed"] == []
