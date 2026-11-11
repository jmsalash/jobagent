"""What the Scored screen is allowed to show him.

It used to show every job ever scored, from every run and every link he pasted, in one
flat list of 71 rows: no way to tell what the last run found, and seven jobs he had
already applied to still offering a "Build the pack" button.
"""
import json
import pytest

from jobagent import db


@pytest.fixture
def conn(tmp_path):
    return db.connect(tmp_path / "t.db")


def _scored(conn, key, score=80, run_id=None, state="analyzed"):
    jid, _ = db.upsert_job(conn, dedupe_key=key, title="Head of AI", company="Acme",
                           location="London", source="adzuna", apply_url="https://x/1",
                           description="d")
    db.save_analysis(conn, jid, '{"title": "Head of AI"}', json.dumps({"score": score}))
    db.set_job_state(conn, jid, state)
    if run_id is not None:
        db.set_job_scored_run(conn, jid, run_id)
    return jid


def test_migration_adds_scored_run_id(tmp_path):
    p = tmp_path / "m.db"
    db.connect(p).close()
    conn = db.connect(p)  # a second connect must not trip over the existing column
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(jobs)")}
    assert "scored_run_id" in cols


def test_scored_jobs_can_be_narrowed_to_one_run(conn):
    from_run_4 = _scored(conn, "a", run_id=4)
    from_run_5 = _scored(conn, "b", run_id=5)
    assert [r["id"] for r in db.scored_jobs(conn, run_id=5)] == [from_run_5]
    assert [r["id"] for r in db.scored_jobs(conn, run_id=4)] == [from_run_4]
    assert {r["id"] for r in db.scored_jobs(conn)} == {from_run_4, from_run_5}


def test_a_pasted_link_can_be_asked_for_on_its_own(conn):
    """A job he pasted into On demand belongs to no run, so it is its own bucket rather
    than something that turns up under whichever run happened to be nearest in time."""
    pasted = _scored(conn, "a")
    _scored(conn, "b", run_id=5)
    assert [r["id"] for r in db.scored_jobs(conn, run_id=db.PASTED)] == [pasted]


def test_scored_jobs_reports_which_run_found_each_job(conn):
    _scored(conn, "a", run_id=5)
    assert db.scored_jobs(conn)[0]["scored_run_id"] == 5


def test_a_job_he_has_already_applied_to_is_not_offered_again(conn):
    """Seven of his 71 were already sent. They stayed on the list with a live button and
    a small grey note, which is exactly backwards: the decision is made, so the row is
    not what this screen is for."""
    open_job = _scored(conn, "a")
    applied = _scored(conn, "b")
    db.create_application(conn, applied, "applied")
    assert [r["id"] for r in db.scored_jobs(conn)] == [open_job]


def test_handled_jobs_can_still_be_asked_for(conn):
    """Hidden, not deleted. He has to be able to see what he decided and when."""
    open_job = _scored(conn, "a")
    applied = _scored(conn, "b")
    db.create_application(conn, applied, "applied")
    rows = db.scored_jobs(conn, include_handled=True)
    assert {r["id"] for r in rows} == {open_job, applied}


def test_a_job_whose_pack_is_being_built_is_treated_as_handled(conn):
    """It is already costing him a dozen model calls. Offering the button again would
    start a second pack for the same ad."""
    building = _scored(conn, "a")
    db.create_application(conn, building, "generating")
    assert db.scored_jobs(conn) == []


def test_a_job_waiting_in_the_queue_is_treated_as_handled(conn):
    """The pack exists and is waiting on his approval in the Queue. The spend decision
    this screen exists for has already been made."""
    for status in ("ready", "queued", "approved", "critics_unresolved"):
        jid = _scored(conn, f"k-{status}")
        db.create_application(conn, jid, status)
    assert db.scored_jobs(conn) == []


def test_a_job_whose_pack_failed_is_still_offered(conn):
    """A failed pack means no pack exists, so the decision is still open and the button
    has to stay. Hiding these would strand them where nothing could reach them."""
    for status in ("failed", "cv_failed", "analysis_failed"):
        jid = _scored(conn, f"k-{status}")
        db.create_application(conn, jid, status)
    assert len(db.scored_jobs(conn)) == 3


def test_a_job_only_scored_is_still_offered(conn):
    """"scored" is where a scoring pass leaves an application: read, analysed, priced,
    and waiting on precisely this decision."""
    jid = _scored(conn, "a")
    db.create_application(conn, jid, "scored")
    assert [r["id"] for r in db.scored_jobs(conn)] == [jid]


def test_scored_jobs_honours_the_profile_it_is_given(conn):
    """The parameter has been accepted and then ignored in the SQL since it was added,
    so /api/jobs/scored?profile_id=2 quietly returned everything."""
    mine, _ = db.upsert_job(conn, dedupe_key="mine", title="T", company="C",
                            location="L", source="s", apply_url="u", description="d",
                            profile_id=1)
    theirs, _ = db.upsert_job(conn, dedupe_key="theirs", title="T", company="C",
                              location="L", source="s", apply_url="u", description="d",
                              profile_id=2)
    for jid in (mine, theirs):
        db.save_analysis(conn, jid, "{}", '{"score": 80}')
        db.set_job_state(conn, jid, "analyzed")
    assert [r["id"] for r in db.scored_jobs(conn, profile_id=1)] == [mine]


def test_min_score_still_applies(conn):
    low = _scored(conn, "a", score=40)
    high = _scored(conn, "b", score=90)
    assert [r["id"] for r in db.scored_jobs(conn, min_score=70)] == [high]
    assert {r["id"] for r in db.scored_jobs(conn)} == {low, high}


def test_run_counts_say_how_many_jobs_each_run_left_to_decide(conn):
    """What the run picker puts beside each run, so choosing one is not a guess."""
    pid = db.create_profile(conn, name="p")
    run = db.create_run(conn, pid)
    db.finish_run(conn, run, "{}", "[]")
    _scored(conn, "a", run_id=run)
    _scored(conn, "b", run_id=run)
    handled = _scored(conn, "c", run_id=run)
    db.create_application(conn, handled, "applied")
    row = db.list_runs(conn, pid)[0]
    assert row["scored_count"] == 3
    assert row["open_count"] == 2


def _run(conn, pid, started, finished):
    rid = db.create_run(conn, pid)
    conn.execute("UPDATE runs SET started = ?, finished = ? WHERE id = ?",
                 (started, finished, rid))
    conn.commit()
    return rid


def _scored_at(conn, key, created, source="adzuna"):
    jid, _ = db.upsert_job(conn, dedupe_key=key, title="Head of AI", company="Acme",
                           location="London", source=source, apply_url="u",
                           description="d")
    aid = db.save_analysis(conn, jid, "{}", '{"score": 80}')
    conn.execute("UPDATE analyses SET created = ? WHERE id = ?", (created, aid))
    db.set_job_state(conn, jid, "analyzed")
    conn.commit()
    return jid


def test_backfill_attributes_a_job_to_the_run_that_was_going_at_the_time(conn):
    """His 71 scored jobs predate the column entirely. Nothing links them to a run, so
    the picker would open on an empty "latest run" unless they are placed after the
    fact, and the timestamps are the only evidence left of which run scored what."""
    pid = db.create_profile(conn, name="p")
    early = _run(conn, pid, "2026-08-26 21:29:47", "2026-08-26 23:09:02")
    late = _run(conn, pid, "2026-08-28 06:57:34", "2026-08-28 07:18:34")
    from_early = _scored_at(conn, "a", "2026-08-26 22:14:00")
    from_late = _scored_at(conn, "b", "2026-08-28 07:02:11")

    filled = db.backfill_scored_runs(conn)

    assert filled == 2
    stamps = dict(conn.execute("SELECT id, scored_run_id FROM jobs").fetchall())
    assert stamps[from_early] == early
    assert stamps[from_late] == late


def test_backfill_leaves_a_job_scored_outside_every_run_alone(conn):
    """A link he pasted into On demand was scored whenever he pasted it, which is
    normally nowhere near a run. NULL is the right answer: it means "you asked for
    this one", and the picker shows it under Pasted by me."""
    pid = db.create_profile(conn, name="p")
    _run(conn, pid, "2026-08-26 21:29:47", "2026-08-26 23:09:02")
    pasted = _scored_at(conn, "a", "2026-08-27 15:00:00", source="ondemand")
    assert db.backfill_scored_runs(conn) == 0
    row = conn.execute("SELECT scored_run_id FROM jobs WHERE id = ?", (pasted,)).fetchone()
    assert row["scored_run_id"] is None


def test_backfill_never_overwrites_a_stamp_a_run_made_itself(conn):
    pid = db.create_profile(conn, name="p")
    real = _run(conn, pid, "2026-08-26 21:29:47", "2026-08-26 23:09:02")
    other = _run(conn, pid, "2026-08-28 06:57:34", "2026-08-28 07:18:34")
    jid = _scored_at(conn, "a", "2026-08-26 22:14:00")
    db.set_job_scored_run(conn, jid, other)
    assert db.backfill_scored_runs(conn) == 0
    row = conn.execute("SELECT scored_run_id FROM jobs WHERE id = ?", (jid,)).fetchone()
    assert row["scored_run_id"] == other
    assert row["scored_run_id"] != real


def test_backfill_uses_the_first_score_not_a_later_rescore(conn):
    """Challenging a critic writes a fresh analysis row, often days later. Matching on
    the newest one would move a job the run found into whatever run happened to be
    running when he argued with it, or out of every run entirely."""
    pid = db.create_profile(conn, name="p")
    found_by = _run(conn, pid, "2026-08-26 21:29:47", "2026-08-26 23:09:02")
    _run(conn, pid, "2026-08-28 06:57:34", "2026-08-28 07:18:34")
    jid = _scored_at(conn, "a", "2026-08-26 22:14:00")
    later = db.save_analysis(conn, jid, "{}", '{"score": 85}')
    conn.execute("UPDATE analyses SET created = ? WHERE id = ?",
                 ("2026-08-28 07:05:00", later))
    conn.commit()

    db.backfill_scored_runs(conn)

    row = conn.execute("SELECT scored_run_id FROM jobs WHERE id = ?", (jid,)).fetchone()
    assert row["scored_run_id"] == found_by


def test_backfill_is_safe_to_run_twice(conn):
    pid = db.create_profile(conn, name="p")
    _run(conn, pid, "2026-08-26 21:29:47", "2026-08-26 23:09:02")
    _scored_at(conn, "a", "2026-08-26 22:14:00")
    assert db.backfill_scored_runs(conn) == 1
    assert db.backfill_scored_runs(conn) == 0
