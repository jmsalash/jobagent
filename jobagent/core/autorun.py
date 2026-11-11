import asyncio
import json
import logging
import os
import sqlite3
from pathlib import Path

from jobagent import db
from jobagent.core.llm import SEARCH
from jobagent.core.analyze import analyze
from jobagent.core.filters import post_filter, pre_filter
from jobagent.core.llm import LLMError
from jobagent.core.place import city_key, normalise_location
from jobagent.core.rank import rank_job
from jobagent.core.sanitize import sanitize as _sanitize
from jobagent.core.score import score_fit
from jobagent.cv.docx_edit import DocxPackage, EditError
from jobagent.cv.masters import master_path, pick_region
from jobagent.ingest import adecco, adzuna, ats, hn, jobserve, jobspy_adapter, remoteok, remotive, reed, wwr  # noqa: F401 - imports register the adapters
from jobagent.ingest.countries import expand
from jobagent.ingest.base import ADAPTERS, AdapterSkip, RawJob, SearchCriteria, dedupe_key

SEARCH_CONCURRENCY = int(os.environ.get("JOBAGENT_SEARCH_CONCURRENCY", "4") or 4)

log = logging.getLogger("jobagent.autorun")


async def _fetch_all(profile: dict, conn) -> tuple[list[RawJob], dict, list[str]]:
    queries = json.loads(profile.get("queries_json") or "[]")
    countries = expand(json.loads(profile.get("countries_json") or '["gb"]')) or ["gb"]
    sources = json.loads(profile.get("sources_json") or "[]") or list(ADAPTERS)
    companies = db.list_companies(conn)
    counts: dict = {}
    errors: list[str] = []
    jobs: list[RawJob] = []
    for source in sources:
        fetch = ADAPTERS.get(source)
        if fetch is None:
            errors.append(f"{source}: unknown adapter")
            continue
        counts[source] = {"fetched": 0, "new": 0}
        # One search over all the countries: each site is asked once per role, with
        # the whole list. Sites limited to one country per request go through it.
        crits = ([SearchCriteria(query=q) for q in queries] if source == "ats"
                 else [SearchCriteria(query=q, country=countries[0], countries=countries)
                       for q in queries])
        for crit in crits:
            try:
                batch = (await fetch(crit, companies=companies) if source == "ats"
                         else await fetch(crit))
            except AdapterSkip as e:
                counts[source]["skipped"] = str(e)
                break
            except Exception as e:  # noqa: BLE001 - one source never aborts the run
                errors.append(_sanitize(f"{source}: {e}"))
                log.warning("adapter %s failed: %s", source, e)
                continue
            counts[source]["fetched"] += len(batch)
            jobs.extend(batch)
    return jobs, counts, errors


def _backlog_rawjob(row: dict) -> RawJob:
    """Rebuild a RawJob from a stored `jobs` row so a previously-stranded job
    (capped out of an earlier run by max_analyze) re-enters pre_filter/analysis
    identically to a freshly-fetched one."""
    try:
        raw = json.loads(row.get("raw_json") or "{}")
    except (TypeError, ValueError):
        raw = {}
    return RawJob(
        title=row["title"], company=row["company"], location=row["location"],
        description=row.get("description") or "", apply_url=row["apply_url"],
        source=row["source"], country=row.get("country"),
        salary_min=row.get("salary_min"), salary_max=row.get("salary_max"),
        salary_currency=row.get("salary_currency"),
        salary_disclosed=bool(row.get("salary_disclosed")),
        remote_hint=row.get("remote_policy") or "unclear",
        employment_hint=row.get("employment_type") or "unclear",
        raw=raw)


def _rank_fields(rj: RawJob) -> dict:
    """The subset of a fetched ad the ranker reads, as a plain dict."""
    return {"title": rj.title, "company": rj.company, "description": rj.description,
            "salary_min": rj.salary_min, "salary_max": rj.salary_max,
            "salary_disclosed": rj.salary_disclosed, "remote_policy": rj.remote_hint}


# The task running each search, so it can be stopped: by profile id. Set for scheduled
# and on-demand runs alike, since both go through run_profile.
RUNNING: dict[int, asyncio.Task] = {}


def is_running(profile_id: int) -> bool:
    task = RUNNING.get(profile_id)
    return task is not None and not task.done()


def cancel_run(profile_id: int) -> bool:
    """Stop the running search for this profile. False when nothing is running."""
    task = RUNNING.get(profile_id)
    if task is None or task.done():
        return False
    task.cancel()
    return True


async def run_profile(profile_id: int, conn: sqlite3.Connection, output_root: Path) -> int:
    profile = db.get_profile(conn, profile_id)
    if profile is None:
        raise ValueError(f"no such profile: {profile_id}")
    run_id = db.create_run(conn, profile_id)
    totals = {"filtered": 0, "analyzed": 0, "scored": 0}
    counts: dict = {}
    errors: list[str] = []
    me = asyncio.current_task()
    if me is not None:
        RUNNING[profile_id] = me

    try:
        raw_jobs, counts, errors = await _fetch_all(profile, conn)

        new_ids: list[tuple[int, RawJob]] = []
        places: dict[int, dict] = {}
        for rj in raw_jobs:
            # Normalised BEFORE the upsert, because the dedupe key is built from the
            # country and no longer from whatever string the adapter sent. Kept so the
            # ranking pass below can store it without normalising the same ad twice.
            place = normalise_location(rj.location, rj.country)
            jid, is_new = db.upsert_job(
                conn, dedupe_key=dedupe_key(rj.company, rj.title, place["country"]),
                title=rj.title, company=rj.company, location=rj.location, source=rj.source,
                apply_url=rj.apply_url, description=rj.description, country=rj.country,
                salary_min=rj.salary_min, salary_max=rj.salary_max,
                salary_currency=rj.salary_currency, salary_disclosed=int(rj.salary_disclosed),
                remote_policy=rj.remote_hint, employment_type=rj.employment_hint,
                raw_json=json.dumps(rj.raw)[:20000], profile_id=profile_id)
            if is_new:
                # One statement, so the key is created before it is read. Written as a
                # setdefault feeding its own subscript, the right side ran first and an
                # adapter stamping a RawJob with a name other than its registry key
                # ("ats" fetches, "greenhouse" jobs) raised KeyError, which the bare
                # except around the run swallowed into "run aborted" after job one.
                bucket = counts.setdefault(rj.source, {"fetched": 0, "new": 0})
                bucket["new"] = bucket.get("new", 0) + 1
                new_ids.append((jid, rj))
                places[jid] = place

        # Jobs stranded 'new' by a prior run's max_analyze cap: upsert_job would
        # report them as not-new on re-fetch (dedupe_key already exists), so they
        # would otherwise never re-enter the pipeline. Fresh jobs are ordered
        # first (already in new_ids) so they keep priority under the cap.
        seen_ids = {jid for jid, _ in new_ids}
        for row in db.list_jobs_by_state(conn, "new", profile_id=profile_id):
            if row["id"] in seen_ids:
                continue
            new_ids.append((row["id"], _backlog_rawjob(row)))

        survivors: list[tuple[int, RawJob]] = []
        for jid, rj in new_ids:
            # Ranked whatever happens to it next, including being filtered out. A score on
            # every row is what makes the discarded ones browsable in a sensible order
            # rather than a wall of 900 rows in fetch order.
            points, why = rank_job(_rank_fields(rj), profile)
            db.set_job_rank(conn, jid, points, why)
            # Location normalised on the way in, so the browse filters have something
            # consistent to compare. The raw string stays on the row for display. A
            # backlog job re-entering here was not normalised above, so it is done now.
            place = places.get(jid) or normalise_location(rj.location, rj.country)
            db.set_job_place(conn, jid, place["city"], city_key(place["city"]),
                             place["country"])
            reason = pre_filter(rj, profile)
            if reason:
                db.set_job_state(conn, jid, "filtered", reason)
                totals["filtered"] += 1
            else:
                survivors.append((jid, rj, points))

        # The analyse budget is the scarce thing in this whole system: a couple of dozen
        # model calls against several hundred fetched ads. Spending it in fetch order
        # meant the jobs that got looked at were chosen by which API answered first.
        survivors.sort(key=lambda s: s[2], reverse=True)
        totals["skipped_over_budget"] = max(0, len(survivors) - profile["max_analyze"])

        master_cache: dict[tuple[str, str], str] = {}
        preferences = db.list_preferences(conn)
        # Career facts only. A run scores jobs they have never seen, so there is no
        # application whose job-scoped remarks ("their site says this one is remote")
        # could apply, and letting those through would score every job in the run
        # against something true of one unrelated ad.
        evidence = db.career_evidence(conn)
        # Several jobs are scored at once: each one is two model calls in a row, and one
        # at a time a 25-job run took close to an hour on the cheaper, slower-thinking model.
        sem = asyncio.Semaphore(SEARCH_CONCURRENCY)

        async def score_one(jid, rj):
            async with sem:
                try:
                    analysis = await analyze(rj.description or rj.title, model=SEARCH)
                    # Counted here, not after scoring: "analyzed" is what the run spent a
                    # model call on, and the gap between it and "scored" is exactly the jobs
                    # the post-filter threw out once the ad's real terms were known. Counting
                    # both at the end made the two numbers identical and hid that gap.
                    totals["analyzed"] += 1
                    reason = post_filter(analysis, profile)
                    if reason:
                        db.set_job_state(conn, jid, "filtered", reason)
                        totals["filtered"] += 1
                        return
                    key = (analysis.role_family, pick_region(analysis.country, analysis.remote_policy))
                    if key not in master_cache:
                        master_cache[key] = DocxPackage.load(master_path(*key)).extract_text()
                    fit = await score_fit(analysis, master_cache[key], preferences=preferences,
                                          evidence=evidence, model=SEARCH)
                    db.save_analysis(conn, jid, json.dumps(analysis.to_dict()), json.dumps(fit.to_dict()))
                    db.set_job_state(conn, jid, "analyzed")
                    # Stamped here and only here: this is the moment a model call was spent
                    # and the job became something they have to decide about. A job carried over
                    # from an earlier run's backlog belongs to THIS run, because this is the
                    # one that put it in front of them.
                    db.set_job_scored_run(conn, jid, run_id)
                    totals["scored"] += 1
                except LLMError as e:
                    errors.append(_sanitize(f"analyze job {jid}: {e}"))
                except EditError as e:
                    errors.append(_sanitize(f"master job {jid}: {e}"))

        await asyncio.gather(*(score_one(jid, rj)
                               for jid, rj, _points in survivors[: profile["max_analyze"]]))
    except asyncio.CancelledError:
        # Stopped by them. What was scored before the stop stays scored; the run is closed
        # with a note so it never sits as "running or interrupted".
        errors.append("stopped by you")
        raise
    except Exception as e:  # noqa: BLE001 - a run must always finish; error surfaces in the log
        errors.append(_sanitize(f"run aborted: {e}"))
        log.exception("run %s aborted", run_id)
    finally:
        if RUNNING.get(profile_id) is me:
            RUNNING.pop(profile_id, None)
        counts["_totals"] = totals
        db.finish_run(conn, run_id, json.dumps(counts), json.dumps(errors))

    return run_id
