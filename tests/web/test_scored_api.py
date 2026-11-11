"""The Scored screen's endpoint, once it had to answer "which run" and "still open".
"""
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


def _scored(conn, key, run_id=None, score=80):
    jid, _ = dbmod.upsert_job(conn, dedupe_key=key, title="Head of AI", company="Acme",
                              location="London", source="adzuna", apply_url="u",
                              description="d")
    dbmod.save_analysis(conn, jid, '{"title": "Head of AI"}', json.dumps({"score": score}))
    dbmod.set_job_state(conn, jid, "analyzed")
    if run_id is not None:
        dbmod.set_job_scored_run(conn, jid, run_id)
    return jid


def test_scored_can_be_narrowed_to_one_run(app_env):
    client, conn = app_env
    old = _scored(conn, "a", run_id=4)
    latest = _scored(conn, "b", run_id=5)
    assert [r["id"] for r in client.get("/api/jobs/scored?run_id=5").json()] == [latest]
    assert [r["id"] for r in client.get("/api/jobs/scored?run_id=4").json()] == [old]
    assert len(client.get("/api/jobs/scored").json()) == 2


def test_pasted_links_are_their_own_bucket(app_env):
    client, conn = app_env
    pasted = _scored(conn, "a")
    _scored(conn, "b", run_id=5)
    rows = client.get("/api/jobs/scored?run_id=pasted").json()
    assert [r["id"] for r in rows] == [pasted]


def test_a_run_id_that_is_not_a_number_is_rejected_rather_than_ignored(app_env):
    """Silently returning everything for a bad filter is how the ignored `profile_id`
    parameter went unnoticed for as long as it did."""
    client, _ = app_env
    assert client.get("/api/jobs/scored?run_id=banana").status_code == 400


def test_an_applied_job_is_not_returned(app_env):
    client, conn = app_env
    open_job = _scored(conn, "a")
    applied = _scored(conn, "b")
    dbmod.create_application(conn, applied, "applied")
    assert [r["id"] for r in client.get("/api/jobs/scored").json()] == [open_job]


def test_handled_jobs_come_back_when_asked_for(app_env):
    client, conn = app_env
    open_job = _scored(conn, "a")
    applied = _scored(conn, "b")
    dbmod.create_application(conn, applied, "applied")
    rows = client.get("/api/jobs/scored?include_handled=true").json()
    assert {r["id"] for r in rows} == {open_job, applied}


def test_runs_carry_the_counts_the_picker_shows(app_env):
    client, conn = app_env
    pid = dbmod.create_profile(conn, name="AI Leader")
    rid = dbmod.create_run(conn, pid)
    dbmod.finish_run(conn, rid, "{}", "[]")
    _scored(conn, "a", run_id=rid)
    handled = _scored(conn, "b", run_id=rid)
    dbmod.create_application(conn, handled, "applied")
    run = client.get("/api/runs").json()[0]
    assert run["scored_count"] == 2
    assert run["open_count"] == 1
    assert run["profile_name"] == "AI Leader"
