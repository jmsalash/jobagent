import logging
from pathlib import Path

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from jobagent import db
from jobagent.core.autorun import run_profile

log = logging.getLogger("jobagent.scheduler")

DEFAULT_INTERVAL_MINUTES = 1440


class RunGuard:
    def __init__(self) -> None:
        self._running: set[int] = set()

    def acquire(self, profile_id: int) -> bool:
        if profile_id in self._running:
            return False
        self._running.add(profile_id)
        return True

    def release(self, profile_id: int) -> None:
        self._running.discard(profile_id)


async def guarded_run(profile_id: int, conn, output_root: Path, guard: RunGuard) -> int | None:
    if not guard.acquire(profile_id):
        log.info("profile %s already running; skipped", profile_id)
        return None
    try:
        return await run_profile(profile_id, conn, output_root)
    except Exception as e:  # noqa: BLE001 - a crashed run must never wedge the guard
        log.warning("run for profile %s crashed: %s", profile_id, e)
        return None
    finally:
        guard.release(profile_id)


def build_scheduler(conn, output_root: Path, guard: RunGuard) -> AsyncIOScheduler:
    sched = AsyncIOScheduler()
    for p in db.list_profiles(conn):
        if not p["active"]:
            continue
        sched.add_job(guarded_run, "interval", minutes=p["interval_minutes"],
                      id=f"profile-{p['id']}", args=[p["id"], conn, output_root, guard])
    return sched


def sync_scheduler(sched, conn, output_root: Path, guard: RunGuard) -> None:
    """Reconcile scheduled jobs with the current profile rows."""
    wanted = {f"profile-{p['id']}": p for p in db.list_profiles(conn) if p["active"]}
    for job in list(sched.get_jobs()):
        if job.id not in wanted:
            job.remove()
    for job_id, p in wanted.items():
        interval_minutes = p["interval_minutes"] or DEFAULT_INTERVAL_MINUTES
        seconds = interval_minutes * 60
        existing = sched.get_job(job_id)
        if existing is None:
            sched.add_job(guarded_run, "interval", minutes=interval_minutes,
                          id=job_id, args=[p["id"], conn, output_root, guard])
        elif int(existing.trigger.interval.total_seconds()) != seconds:
            existing.reschedule("interval", minutes=interval_minutes)
