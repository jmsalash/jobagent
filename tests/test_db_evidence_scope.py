"""Evidence scoping at the storage layer: who is allowed to read what he said."""
import pytest

from jobagent import db


@pytest.fixture
def conn(tmp_path):
    return db.connect(tmp_path / "t.db")


def _app(conn, dedupe_key="k1", title="Head of AI", company="Acme"):
    jid, _ = db.upsert_job(conn, dedupe_key=dedupe_key, title=title, company=company,
                           location="London", source="ondemand", apply_url="", description="d")
    return db.create_application(conn, jid, "ready")


def test_evidence_defaults_to_career_scope(conn):
    db.add_evidence(conn, "I used ROS and Gazebo at Contoso Labs")
    assert db.list_evidence(conn)[0]["scope"] == "career"


def test_unknown_scope_is_refused(conn):
    with pytest.raises(ValueError):
        db.add_evidence(conn, "x", scope="personal")
    with pytest.raises(ValueError):
        db.set_evidence_scope(conn, 1, "personal")


def test_job_scope_without_an_application_is_refused(conn):
    # A job-scoped row is only ever read through its application, so one without an
    # application is a silent sink: stored, listed, and reachable by nothing.
    with pytest.raises(ValueError):
        db.add_evidence(conn, "their site says it is remote", scope="job")
    eid = db.add_evidence(conn, "a standing fact")
    with pytest.raises(ValueError):
        db.set_evidence_scope(conn, eid, "job")
    assert db.career_evidence(conn) == ["a standing fact"]


def test_a_job_remark_never_reaches_another_application(conn):
    a = _app(conn, dedupe_key="k1")
    b = _app(conn, dedupe_key="k2", title="Director", company="Acme Robotics")
    db.add_evidence(conn, "career fact", scope="career")
    db.add_evidence(conn, "their site says THIS one is remote", application_id=a, scope="job")

    assert db.evidence_for_application(conn, a) == [
        "career fact", "their site says THIS one is remote"]
    assert db.evidence_for_application(conn, b) == ["career fact"]


def test_career_evidence_excludes_every_job_remark(conn):
    a = _app(conn)
    db.add_evidence(conn, "career fact", scope="career")
    db.add_evidence(conn, "for that salary I would commute", application_id=a, scope="job")
    assert db.career_evidence(conn) == ["career fact"]


def test_scope_can_be_corrected(conn):
    a = _app(conn)
    eid = db.add_evidence(conn, "I have point cloud experience", application_id=a, scope="job")
    assert db.career_evidence(conn) == []
    db.set_evidence_scope(conn, eid, "career")
    assert db.career_evidence(conn) == ["I have point cloud experience"]


def test_list_evidence_names_the_ad_a_job_remark_belongs_to(conn):
    a = _app(conn, title="Member of Technical Staff", company="Reka AI")
    db.add_evidence(conn, "their site says it is remote", application_id=a, scope="job")
    row = db.list_evidence(conn)[0]
    assert row["job_company"] == "Reka AI"
    assert row["job_title"] == "Member of Technical Staff"


def test_career_evidence_has_no_ad_attached(conn):
    db.add_evidence(conn, "career fact")
    row = db.list_evidence(conn)[0]
    assert row["job_company"] is None and row["application_id"] is None


def test_deleting_an_application_keeps_the_career_facts_typed_into_it(conn):
    # A durable fact about him happened to be typed while challenging this pack. Deleting
    # the pack must not quietly delete what he told the system about himself.
    a = _app(conn)
    db.add_evidence(conn, "I used ROS and Gazebo at Contoso Labs", application_id=a, scope="career")
    db.add_evidence(conn, "their site says THIS one is remote", application_id=a, scope="job")

    db.delete_application(conn, a)

    rows = {r["text"]: r for r in db.list_evidence(conn)}
    # Detached, not orphaned: neither points at an application that is gone.
    assert all(r["application_id"] is None for r in rows.values())
    assert rows["I used ROS and Gazebo at Contoso Labs"]["scope"] == "career"
    assert db.career_evidence(conn) == ["I used ROS and Gazebo at Contoso Labs"]
    # The note about that one ad is worthless to scoring now, but he wrote it, so it is
    # archived where he can see and promote it rather than destroyed. Silently deleting
    # what he wrote is how his simulation evidence disappeared the first time.
    assert rows["their site says THIS one is remote"]["scope"] == "archived"
    assert db.evidence_for_application(conn, a) == ["I used ROS and Gazebo at Contoso Labs"]


def test_deleting_an_ondemand_application_takes_its_job_with_it(conn):
    a = _app(conn)
    db.save_analysis(conn, db.get_application(conn, a)["job_id"], "{}", '{"score": 50}')
    summary = db.delete_application(conn, a)
    assert summary["job_removed"] is True
    assert conn.execute("SELECT COUNT(*) c FROM jobs").fetchone()["c"] == 0
    assert conn.execute("SELECT COUNT(*) c FROM analyses").fetchone()["c"] == 0


def test_deleting_an_application_keeps_a_job_an_automated_run_found(conn):
    # The job belongs to the Scored list and to the dedupe index. Removing it would lose
    # a scored result and let the next run re-fetch the same ad as new.
    jid, _ = db.upsert_job(conn, dedupe_key="from-a-run", title="Head of AI", company="Acme",
                           location="London", source="adzuna", apply_url="", description="d")
    db.save_analysis(conn, jid, "{}", '{"score": 62}')
    db.set_job_state(conn, jid, "analyzed")
    app_id = db.create_application(conn, jid, "ready")

    summary = db.delete_application(conn, app_id)

    assert summary["job_removed"] is False
    assert len(db.scored_jobs(conn)) == 1
    assert db.get_application(conn, app_id) is None


def test_deleting_an_unknown_application_reports_it(conn):
    assert db.delete_application(conn, 999) is None


def test_migration_scopes_pre_existing_rows_by_where_they_came_from(tmp_path):
    """A database written before this column exists must not have its old challenge
    remarks promoted to career facts: they were entered against one ad and most of them
    are about that ad."""
    path = tmp_path / "legacy.db"
    legacy = db.connect(path)
    legacy.execute("DROP TABLE evidence")
    legacy.execute("CREATE TABLE evidence (id INTEGER PRIMARY KEY, text TEXT, "
                   "application_id INTEGER, created TEXT DEFAULT CURRENT_TIMESTAMP)")
    legacy.execute("INSERT INTO evidence (text, application_id) VALUES "
                   "('the ad says hybrid and I would commute', 7)")
    legacy.execute("INSERT INTO evidence (text, application_id) VALUES ('a standing fact', NULL)")
    legacy.commit()
    legacy.close()

    migrated = db.connect(path)
    rows = {r["text"]: r["scope"] for r in db.list_evidence(migrated)}
    assert rows["the ad says hybrid and I would commute"] == "job"
    assert rows["a standing fact"] == "career"


def test_a_deleted_application_never_lends_its_id_to_the_next_one(conn):
    # SQLite reuses the highest rowid after it is deleted. Application ids name output
    # directories, download URLs, and the ids the On demand page keeps in localStorage,
    # so a recycled id makes a stale reference resolve to a different job entirely.
    # Seen for real: one delete and one submit later, /api/packs/9 was a different ad.
    first = _app(conn, dedupe_key="k1")
    db.delete_application(conn, first)
    second = _app(conn, dedupe_key="k2")
    assert second > first


def test_a_deleted_ondemand_job_never_lends_its_id_either(conn):
    a = _app(conn, dedupe_key="k1")
    job_id = db.get_application(conn, a)["job_id"]
    db.delete_application(conn, a)
    new_job = db.create_job(conn, title="t", company="c", location="l",
                            source="ondemand", apply_url="", description="d")
    assert new_job > job_id


def test_the_floor_survives_reopening_the_database(tmp_path):
    path = tmp_path / "t.db"
    conn = db.connect(path)
    a = _app(conn, dedupe_key="k1")
    db.delete_application(conn, a)
    conn.close()

    reopened = db.connect(path)
    assert _app(reopened, dedupe_key="k2") > a
