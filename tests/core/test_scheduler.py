import pytest
from jobagent import db
from jobagent.core import scheduler as mod
from jobagent.core.scheduler import RunGuard, build_scheduler, guarded_run


def test_run_guard():
    g = RunGuard()
    assert g.acquire(1) is True
    assert g.acquire(1) is False
    g.release(1)
    assert g.acquire(1) is True


async def test_guarded_run_skips_overlap(tmp_path, monkeypatch):
    conn = db.connect(tmp_path / "t.db")
    pid = db.create_profile(conn, name="p")
    calls = []
    async def fake_run(profile_id, c, out):
        calls.append(profile_id)
        return 42
    monkeypatch.setattr(mod, "run_profile", fake_run)
    g = RunGuard()
    assert await guarded_run(pid, conn, tmp_path, g) == 42
    g.acquire(pid)
    assert await guarded_run(pid, conn, tmp_path, g) is None
    assert calls == [pid]


async def test_guarded_run_releases_on_crash(tmp_path, monkeypatch):
    conn = db.connect(tmp_path / "t.db")
    pid = db.create_profile(conn, name="p2")
    async def boom(profile_id, c, out):
        raise RuntimeError("x")
    monkeypatch.setattr(mod, "run_profile", boom)
    g = RunGuard()
    assert await guarded_run(pid, conn, tmp_path, g) is None
    assert g.acquire(pid) is True  # released despite the crash


def test_build_scheduler_one_job_per_active_profile(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.create_profile(conn, name="a", interval_minutes=60)
    db.create_profile(conn, name="b", active=0)
    sched = build_scheduler(conn, tmp_path, RunGuard())
    jobs = sched.get_jobs()
    assert len(jobs) == 1 and jobs[0].id.startswith("profile-")


def test_sync_scheduler_adds_removes_and_reschedules(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    a = db.create_profile(conn, name="a", interval_minutes=60)
    guard = RunGuard()
    sched = build_scheduler(conn, tmp_path, guard)
    assert [j.id for j in sched.get_jobs()] == [f"profile-{a}"]

    b = db.create_profile(conn, name="b", interval_minutes=30)
    mod.sync_scheduler(sched, conn, tmp_path, guard)
    assert {j.id for j in sched.get_jobs()} == {f"profile-{a}", f"profile-{b}"}

    db.update_profile(conn, a, active=0)
    mod.sync_scheduler(sched, conn, tmp_path, guard)
    assert {j.id for j in sched.get_jobs()} == {f"profile-{b}"}

    db.update_profile(conn, b, interval_minutes=15)
    mod.sync_scheduler(sched, conn, tmp_path, guard)
    job = sched.get_job(f"profile-{b}")
    assert int(job.trigger.interval.total_seconds()) == 15 * 60


def test_sync_scheduler_defaults_null_interval(tmp_path):
    """A raw API caller can PUT interval_minutes: null; sync_scheduler must not
    crash (interval_minutes * 60 would TypeError on None) and should fall back
    to a sensible default instead of masking an otherwise-successful write."""
    conn = db.connect(tmp_path / "t.db")
    a = db.create_profile(conn, name="a", interval_minutes=60)
    guard = RunGuard()
    sched = build_scheduler(conn, tmp_path, guard)

    db.update_profile(conn, a, interval_minutes=None)
    mod.sync_scheduler(sched, conn, tmp_path, guard)  # must not raise

    job = sched.get_job(f"profile-{a}")
    assert int(job.trigger.interval.total_seconds()) == mod.DEFAULT_INTERVAL_MINUTES * 60
