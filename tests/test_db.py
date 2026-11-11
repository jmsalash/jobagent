import pytest
from jobagent import db


@pytest.fixture
def conn(tmp_path):
    return db.connect(tmp_path / "t.db")


def test_job_application_roundtrip(conn):
    job_id = db.create_job(conn, title="Head of AI", company="Acme", location="London",
                           source="ondemand", apply_url="https://x", description="ad text")
    db.save_analysis(conn, job_id, '{"title": "Head of AI"}', '{"score": 80}')
    app_id = db.create_application(conn, job_id, "running")
    db.update_application(conn, app_id, status="done", cover_letter="Dear Acme")
    row = db.get_application(conn, app_id)
    assert row["status"] == "done" and row["company"] == "Acme"
    assert row["fit_json"] == '{"score": 80}' and row["cover_letter"] == "Dear Acme"


def test_update_rejects_unknown_fields(conn):
    job_id = db.create_job(conn, title="t", company="c", location="l", source="s",
                           apply_url="u", description="d")
    app_id = db.create_application(conn, job_id, "running")
    with pytest.raises(ValueError):
        db.update_application(conn, app_id, hacker="x")


def test_get_missing_application(conn):
    assert db.get_application(conn, 999) is None


def test_update_application_with_zero_fields(conn):
    job_id = db.create_job(conn, title="t", company="c", location="l", source="s",
                           apply_url="u", description="d")
    app_id = db.create_application(conn, job_id, "running")
    # Bare update with no fields should succeed and only touch updated timestamp
    db.update_application(conn, app_id)
    row = db.get_application(conn, app_id)
    assert row is not None
    assert row["status"] == "running"  # Status unchanged
    assert row["updated"] is not None  # updated timestamp was set


def test_get_application_returns_latest_analysis(conn):
    job_id = db.create_job(conn, title="t", company="c", location="l", source="s",
                           apply_url="u", description="d")
    db.save_analysis(conn, job_id, '{"version": 1}', '{"score": 70}')
    db.save_analysis(conn, job_id, '{"version": 2}', '{"score": 85}')
    app_id = db.create_application(conn, job_id, "running")
    row = db.get_application(conn, app_id)
    # Should return latest analysis (highest id)
    assert row["analysis_json"] == '{"version": 2}'
    assert row["fit_json"] == '{"score": 85}'


def test_get_application_with_no_analyses(conn):
    job_id = db.create_job(conn, title="t", company="c", location="l", source="s",
                           apply_url="u", description="d")
    app_id = db.create_application(conn, job_id, "running")
    # No analyses created for this job
    row = db.get_application(conn, app_id)
    assert row is not None
    assert row["title"] == "t"  # Job data present
    assert row["analysis_json"] is None  # No analysis
    assert row["fit_json"] is None


def test_a_run_left_open_by_a_dead_process_is_closed_at_startup(tmp_path):
    # A run only ever finishes from inside the process that started it. One still open
    # means that process is gone, so nothing will ever close it: the profile reads as
    # running for good, and the dashboard falls back to the last run that DID finish,
    # which is how a source installed today kept reporting itself missing.
    conn = db.connect(tmp_path / "t.db")
    pid = db.create_profile(conn, name="p", queries_json='["ai"]', countries_json='["gb"]')
    done = db.create_run(conn, pid)
    db.finish_run(conn, done, '{"adzuna": {"fetched": 3}}', "[]")
    orphan = db.create_run(conn, pid)

    assert db.close_interrupted_runs(conn) == 1

    rows = {r["id"]: r for r in db.list_runs(conn)}
    assert rows[orphan]["finished"] is not None
    assert "interrupted" in rows[orphan]["errors_json"]
    # The completed run keeps its own counts and errors untouched.
    assert "adzuna" in rows[done]["counts_json"] and rows[done]["errors_json"] == "[]"
    # Idempotent: a second startup has nothing left to close.
    assert db.close_interrupted_runs(conn) == 0
