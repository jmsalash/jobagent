import json
import pytest
from jobagent import db


@pytest.fixture
def conn(tmp_path):
    return db.connect(tmp_path / "t.db")


def test_migration_is_idempotent(tmp_path):
    p = tmp_path / "m.db"
    db.connect(p).close()
    conn = db.connect(p)  # second connect must not fail on existing columns
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(jobs)")}
    assert {"dedupe_key", "job_state", "salary_disclosed", "filtered_reason"} <= cols


def test_upsert_job_dedupes(conn):
    a, new_a = db.upsert_job(conn, dedupe_key="acme|head of ai|london", title="Head of AI",
                             company="Acme", location="London", source="adzuna",
                             apply_url="https://x/1", description="d")
    b, new_b = db.upsert_job(conn, dedupe_key="acme|head of ai|london", title="Head of AI",
                             company="Acme", location="London", source="reed",
                             apply_url="https://x/2", description="d")
    assert new_a is True and new_b is False and a == b


def test_job_state_transitions(conn):
    jid, _ = db.upsert_job(conn, dedupe_key="k", title="t", company="c", location="l",
                           source="s", apply_url="u", description="d")
    db.set_job_state(conn, jid, "filtered", "salary not disclosed")
    row = conn.execute("SELECT job_state, filtered_reason FROM jobs WHERE id=?", (jid,)).fetchone()
    assert row["job_state"] == "filtered" and "salary" in row["filtered_reason"]


def test_profile_crud_and_whitelist(conn):
    pid = db.create_profile(conn, name="AI Leader", queries_json='["head of ai"]')
    db.update_profile(conn, pid, fit_threshold=80)
    assert db.get_profile(conn, pid)["fit_threshold"] == 80
    assert db.list_profiles(conn)[0]["name"] == "AI Leader"
    with pytest.raises(ValueError):
        db.update_profile(conn, pid, hacker="x")


def test_companies_runs_preferences(conn):
    db.create_company(conn, name="Acme", ats_type="greenhouse", board_token="acme")
    assert db.list_companies(conn)[0]["ats_type"] == "greenhouse"
    pid = db.create_profile(conn, name="p")
    rid = db.create_run(conn, pid)
    db.finish_run(conn, rid, json.dumps({"adzuna": {"fetched": 3}}), "[]")
    assert json.loads(db.list_runs(conn, pid)[0]["counts_json"])["adzuna"]["fetched"] == 3
    db.add_preference(conn, "downrank agencies")
    assert db.list_preferences(conn) == ["downrank agencies"]


def test_list_jobs_by_state_excludes_on_demand_jobs(conn):
    # On-demand jobs (created via db.create_job from /api/packs) have job_state
    # 'new' and dedupe_key NULL. They must never be swept into the automated
    # backlog re-entry sweep (list_jobs_by_state(conn, "new")).
    ondemand_id = db.create_job(conn, title="(queued)", company="", location="",
                                source="ondemand", apply_url="", description="")
    upserted_id, is_new = db.upsert_job(conn, dedupe_key="k3", title="t", company="c",
                                        location="l", source="adzuna", apply_url="u",
                                        description="d")
    assert is_new is True
    rows = db.list_jobs_by_state(conn, "new")
    ids = [r["id"] for r in rows]
    assert upserted_id in ids
    assert ondemand_id not in ids
    assert len(rows) == 1


def test_list_jobs_by_state_filters_by_profile_id(conn):
    jid_a, _ = db.upsert_job(conn, dedupe_key="ka", title="t", company="c", location="l",
                             source="s", apply_url="u", description="d", profile_id=1)
    jid_b, _ = db.upsert_job(conn, dedupe_key="kb", title="t", company="c", location="l",
                             source="s", apply_url="u", description="d", profile_id=2)
    rows_a = db.list_jobs_by_state(conn, "new", profile_id=1)
    assert [r["id"] for r in rows_a] == [jid_a]
    rows_b = db.list_jobs_by_state(conn, "new", profile_id=2)
    assert [r["id"] for r in rows_b] == [jid_b]
    rows_all = db.list_jobs_by_state(conn, "new")
    assert {r["id"] for r in rows_all} == {jid_a, jid_b}


def test_upsert_job_stores_profile_id_only_on_insert(conn):
    jid, is_new = db.upsert_job(conn, dedupe_key="kp", title="t", company="c", location="l",
                                source="s", apply_url="u", description="d", profile_id=7)
    assert is_new is True
    row = conn.execute("SELECT profile_id FROM jobs WHERE id=?", (jid,)).fetchone()
    assert row["profile_id"] == 7
    # Existing row untouched on conflict, even with a different profile_id passed.
    jid2, is_new2 = db.upsert_job(conn, dedupe_key="kp", title="t", company="c", location="l",
                                  source="s", apply_url="u", description="d", profile_id=99)
    assert is_new2 is False and jid2 == jid
    row2 = conn.execute("SELECT profile_id FROM jobs WHERE id=?", (jid,)).fetchone()
    assert row2["profile_id"] == 7


def test_migration_adds_profile_id_column_idempotently(tmp_path):
    p = tmp_path / "m2.db"
    db.connect(p).close()
    conn = db.connect(p)
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(jobs)")}
    assert "profile_id" in cols


def test_evidence_crud(conn):
    eid = db.add_evidence(conn, "ROS/Gazebo and CARLA/IsaacSim simulation experience")
    items = db.list_evidence(conn)
    assert len(items) == 1
    assert items[0]["id"] == eid
    assert items[0]["text"] == "ROS/Gazebo and CARLA/IsaacSim simulation experience"
    assert items[0]["application_id"] is None
    assert items[0]["created"]

    db.delete_evidence(conn, eid)
    assert db.list_evidence(conn) == []


def test_evidence_linked_to_application_and_ordered_oldest_first(conn):
    jid, _ = db.upsert_job(conn, dedupe_key="ke", title="t", company="c", location="l",
                           source="s", apply_url="u", description="d")
    app_id = db.create_application(conn, jid, "queued")
    first = db.add_evidence(conn, "first fact", application_id=app_id)
    second = db.add_evidence(conn, "second fact")
    items = db.list_evidence(conn)
    assert [i["id"] for i in items] == [first, second]
    assert items[0]["application_id"] == app_id
    assert items[1]["application_id"] is None


def test_evidence_table_created_idempotently(tmp_path):
    p = tmp_path / "m3.db"
    db.connect(p).close()
    conn = db.connect(p)  # second connect must not fail on existing evidence table
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(evidence)")}
    assert {"id", "text", "application_id", "created"} <= cols


def test_migration_adds_stage_column_idempotently(tmp_path):
    p = tmp_path / "m4.db"
    db.connect(p).close()
    conn = db.connect(p)  # second connect must not fail on existing column
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(applications)")}
    assert "stage" in cols


def test_update_application_accepts_stage(conn):
    jid, _ = db.upsert_job(conn, dedupe_key="kstage", title="t", company="c", location="l",
                           source="s", apply_url="u", description="d")
    app_id = db.create_application(conn, jid, "generating")
    db.update_application(conn, app_id, stage="Tailoring the CV, round 1 of 3")
    row = db.get_application(conn, app_id)
    assert row["stage"] == "Tailoring the CV, round 1 of 3"
    db.update_application(conn, app_id, stage=None)
    row2 = db.get_application(conn, app_id)
    assert row2["stage"] is None


def test_scored_jobs(conn):
    jid, _ = db.upsert_job(conn, dedupe_key="k2", title="t", company="c", location="l",
                           source="s", apply_url="u", description="d")
    db.save_analysis(conn, jid, '{"title": "t"}', '{"score": 77}')
    db.set_job_state(conn, jid, "analyzed")
    rows = db.scored_jobs(conn)
    assert rows and json.loads(rows[0]["fit_json"])["score"] == 77
