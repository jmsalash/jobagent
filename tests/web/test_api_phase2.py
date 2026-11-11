import json
import pytest
from fastapi.testclient import TestClient
from jobagent import db as dbmod
from jobagent.web.app import create_app


@pytest.fixture
def app_env(tmp_path):
    app = create_app(tmp_path / "t.db", tmp_path / "out")
    client = TestClient(app)
    conn = dbmod.connect(tmp_path / "t.db")
    return client, conn


def test_profile_crud(app_env):
    client, _ = app_env
    r = client.post("/api/profiles", json={"name": "AI Leader", "queries_json": '["head of ai"]'})
    pid = r.json()["id"]
    assert client.put(f"/api/profiles/{pid}", json={"fit_threshold": 80}).status_code == 204
    profiles = client.get("/api/profiles").json()
    assert profiles[0]["fit_threshold"] == 80
    assert client.post("/api/profiles", json={"hacker": "x"}).status_code == 400


def test_companies(app_env):
    client, _ = app_env
    r = client.post("/api/companies", json={"name": "Acme", "ats_type": "lever",
                                            "board_token": "acme"})
    assert r.status_code == 200
    assert client.get("/api/companies").json()[0]["board_token"] == "acme"


def test_run_now_and_guard(app_env, monkeypatch):
    client, conn = app_env
    pid = client.post("/api/profiles", json={"name": "p"}).json()["id"]
    async def fake_run(profile_id, c, out):
        return 1
    monkeypatch.setattr("jobagent.web.app.run_profile", fake_run)
    assert client.post(f"/api/profiles/{pid}/run").json()["started"] is True
    client.app.state.guard.acquire(pid)
    assert client.post(f"/api/profiles/{pid}/run").json()["started"] is False


def test_run_now_unknown_profile_returns_404(app_env):
    client, _ = app_env
    r = client.post("/api/profiles/999/run")
    assert r.status_code == 404


def test_no_on_event_deprecation(tmp_path, recwarn):
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("error", DeprecationWarning)
        app = create_app(tmp_path / "w.db", tmp_path / "out")
        with TestClient(app):
            pass
    assert app is not None


def test_runs_and_scored_and_queue(app_env):
    client, conn = app_env
    pid = dbmod.create_profile(conn, name="p2")
    rid = dbmod.create_run(conn, pid)
    dbmod.finish_run(conn, rid, '{"a": {"fetched": 1}}', '["oops"]')
    runs = client.get(f"/api/runs?profile_id={pid}").json()
    assert runs[0]["counts"]["a"]["fetched"] == 1 and "counts_json" not in runs[0]

    jid, _ = dbmod.upsert_job(conn, dedupe_key="k", title="T", company="C", location="L",
                              source="s", apply_url="u", description="d")
    dbmod.save_analysis(conn, jid, '{"title": "T"}', '{"score": 91}')
    dbmod.set_job_state(conn, jid, "analyzed")
    scored = client.get("/api/jobs/scored?min_score=90").json()
    assert scored[0]["fit"]["score"] == 91 and "fit_json" not in scored[0]
    assert client.get("/api/jobs/scored?min_score=95").json() == []

    app_id = dbmod.create_application(conn, jid, "queued")
    dbmod.update_application(conn, app_id, cover_letter="Dear C", critiques_json="[]")
    queue = client.get("/api/queue").json()
    assert queue[0]["company"] == "C" and queue[0]["critiques"] == []


def test_scored_jobs_tolerates_malformed_row_with_null_fit(app_env):
    # A row whose analysis/fit never got written (or was wiped) must not crash
    # the endpoint -- it should come back with fit/analysis as null so the UI
    # can guard against it, and count as unscored (not above any positive
    # min_score) rather than being silently dropped.
    client, conn = app_env
    jid, _ = dbmod.upsert_job(conn, dedupe_key="malformed", title="Broken", company="C",
                              location="L", source="s", apply_url="u", description="d")
    dbmod.save_analysis(conn, jid, None, None)
    dbmod.set_job_state(conn, jid, "analyzed")

    scored = client.get("/api/jobs/scored?min_score=0").json()
    row = next(r for r in scored if r["id"] == jid)
    assert row["fit"] is None and row["analysis"] is None

    assert all(r["id"] != jid for r in client.get("/api/jobs/scored?min_score=1").json())
