"""Stopping a search that is running."""
import asyncio

from jobagent import db
from jobagent.core import autorun


async def test_a_running_search_can_be_stopped_and_its_run_is_closed(tmp_path, monkeypatch):
    conn = db.connect(tmp_path / "t.db")
    pid = db.create_profile(conn, name="p", queries_json='["head of ai"]')
    started = asyncio.Event()

    async def slow_fetch(profile, conn):
        started.set()
        await asyncio.sleep(60)          # a search stuck fetching or scoring
        return [], {}, []

    monkeypatch.setattr(autorun, "_fetch_all", slow_fetch)
    task = asyncio.create_task(autorun.run_profile(pid, conn, tmp_path))
    await started.wait()
    assert autorun.is_running(pid)
    assert autorun.cancel_run(pid) is True
    try:
        await task
    except asyncio.CancelledError:
        pass
    assert not autorun.is_running(pid)
    run = db.list_runs(conn, pid)[0]
    assert run["finished"] and "stopped by you" in run["errors_json"]
    assert autorun.cancel_run(pid) is False          # nothing left to stop
