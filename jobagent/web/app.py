import asyncio
from datetime import date
import base64
import re
import urllib.parse
import json
import logging
import os
import shutil
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from jobagent import db
from jobagent.core.autorun import cancel_run, is_running, run_profile
from jobagent.core.career import candidate_name, has_career, load_career, save_career
from jobagent.core import onboarding
from jobagent.core.rules import ensure_rules_file
from jobagent import paths
from jobagent.core.career_edit import apply_career_addition, record_diff
from jobagent.core.evidence import split_evidence
from jobagent.core import insights as insights_mod
from jobagent.core.insights import cluster_notes
from jobagent.core.llm import LLMError
from jobagent.core import bank as phrase_bank
from jobagent.core import apply_form, apply_settings, browser, linkedin_portal
from jobagent.core.apply_form import FormFiller
from jobagent.core import salary as salary_mod
from jobagent.core.analyze import JobAnalysis
from jobagent.core import translate
from jobagent.core.pipeline import relanguage, LEVELS, review_instructions, revise_pack, rerun_ondemand, run_brief, run_ondemand
from jobagent.core.sanitize import sanitize
from jobagent.core.score import COMPONENTS as score_components
from jobagent.core.scheduler import RunGuard, build_scheduler, sync_scheduler
from jobagent.cv import masters as cv_masters
from jobagent.cv.docx_edit import DocxPackage, EditError
from jobagent.cv.letter_pdf import letter_pdf
from jobagent.cv.template import build_template
from jobagent.cv import own_template

STATIC_DIST = Path(__file__).parent / "static" / "dist"
JSON_FIELDS = {"analysis_json": "analysis", "fit_json": "fit",
               "critiques_json": "critiques", "tailoring_json": "tailoring"}

# "applied" is the state a pack reaches when the user has sent it: submitted, waiting to hear
# back. It used to be filed as needs_manual, which meant two opposite things at once
# ("the submitter could not do this, over to you" and "I have already done this") and was
# the only status listed in both the queue and the tracker, so every job they had actually
# applied for kept reading as unfinished work. Assisted submission does not exist yet, so
# every real submission is the user's own: this is the normal end of a pack, not an exception.
ACTION_STATUS = {"approve": "approved", "reject": "rejected_by_me",
                 "manual": "needs_manual", "applied": "applied"}
APPROVABLE_FROM = {"queued", "ready", "critics_unresolved"}
# Saying "I sent it" is a statement of fact about the outside world, so it is allowed
# from anywhere a pack can sit, including after an approve or a spell in needs_manual.
# What Home groups together (see /api/home).
HOME_REVIEW = ("queued", "ready", "critics_unresolved")
HOME_LATER = ("approved", "needs_manual")
HOME_BUSY = ("pending", "generating")
HOME_INTERVIEW = ("interviewing", "offer")
APPLIED_FROM = {"queued", "ready", "critics_unresolved", "approved", "needs_manual"}
TRACKER_STATUSES = {"queued", "approved", "applied", "needs_manual", "rejected_by_me",
                    "interviewing", "offer", "rejected", "expired"}
IN_FLIGHT_STATUSES = {"generating", "pending"}

DEFAULT_ONDEMAND_CONCURRENCY = 3
MAX_ONDEMAND_BATCH = 25


class PackRequest(BaseModel):
    input: str | None = None
    inputs: list[str] | None = None
    # What they know about this ad that the ad does not say: "their careers page says
    # remote", "I would commute for this one", "I have CARLA experience they want".
    # Recorded before the pipeline starts, so the first pass already accounts for it
    # instead of them challenging a critique that was written without it.
    note: str | None = None
    # No ad: `input` is their own description of the kind of role ("a consultancy
    # role"), and the CV is written straight away at `level`, with no fit score.
    brief: bool = False
    level: str | None = None


# The + jobagent button's own label, which a card's text picks up mid-click.
BUTTON_LABEL = re.compile(r"^(\+ jobagent|Adding…|Added · scoring|In jobagent.*|Try again|Failed.*)$")


class PasswordRequest(BaseModel):
    password: str | None = None


class InsightRequest(BaseModel):
    key: str
    kind: str | None = None
    fix: str | None = None


class FillRequest(BaseModel):
    # What they want the agent to know about this form: "use my Workday account",
    # "the notice period is one month".
    note: str | None = None
    # "fill": stop before Submit. "fill_submit": fill and send. "submit": send the form
    # that is already filled in the open tab. Chosen per job, by the button they press.
    mode: str = "fill"


class ChallengeRequest(BaseModel):
    text: str | None = None


class PackNoteRequest(BaseModel):
    note: str | None = None
    # low | mid | high: see jobagent/core/pipeline.py. None keeps the application's own.
    level: str | None = None


class ReviewRequest(BaseModel):
    # Must-fix notes they want fixed, each with how (optional).
    fix: list[dict] = []
    # Suggestions they ticked.
    apply: list[str] = []


class LevelRequest(BaseModel):
    level: str | None = None


def _note_of(body: "PackNoteRequest | None") -> str:
    """The note a pack request carries, as a string. Three shapes arrive here and all
    three mean "no note": no body at all, a body whose note is null, and a body whose
    note is blank. Writing this inline cost a 500 on every pack started without a note,
    because `x if body else "" or ""` parses as `x if body else ("" or "")` and so
    returns None whenever the body exists but the note does not."""
    return ((body.note if body else None) or "").strip()


class UploadRequest(BaseModel):
    filename: str = ""
    content_base64: str = ""
    notes: str = ""


class AcceptRequest(BaseModel):
    text: str = ""


class CareerRequest(BaseModel):
    text: str | None = None
    # Evidence ids this text folds in. Marked as being in the record only once the text
    # that contains them is actually saved, so a proposal they discard leaves them queued.
    absorbed: list[int] | None = None
    # The record as it was when the page loaded it. If the file has changed since, the
    # save is refused: a page left open for a day once saved a stale copy over a morning
    # of changes. Optional, so scripts that replace the record on purpose still can.
    based_on: str | None = None


def _ondemand_concurrency() -> int:
    raw = os.environ.get("JOBAGENT_ONDEMAND_CONCURRENCY")
    try:
        n = int(raw)
        if n < 1:
            return DEFAULT_ONDEMAND_CONCURRENCY
        return n
    except (TypeError, ValueError):
        return DEFAULT_ONDEMAND_CONCURRENCY


def _extract_entries(req: PackRequest) -> tuple[list[str], bool]:
    """Return (entries, is_batch). Raises HTTPException(400) if nothing usable."""
    if req.inputs is not None:
        entries = [s.strip() for s in req.inputs if s and s.strip()]
        batch = True
    else:
        raw = (req.input or "").strip()
        entries = [raw] if raw else []
        batch = False
    if not entries:
        raise HTTPException(400, "no non-empty input provided")
    if len(entries) > MAX_ONDEMAND_BATCH:
        raise HTTPException(400, f"batch limited to {MAX_ONDEMAND_BATCH} entries (got {len(entries)})")
    return entries, batch


def create_app(db_path: Path, output_root: Path) -> FastAPI:
    conn = db.connect(db_path)
    output_root = Path(output_root)
    output_root.mkdir(parents=True, exist_ok=True)
    tasks: set[asyncio.Task] = set()
    running: dict[int, asyncio.Task] = {}
    # Cancellation the user asked for, as distinct from the event loop tearing down at
    # shutdown. Both arrive as CancelledError, but only one of them should tell them he
    # cancelled it; the other is a restart, which `_recover_ondemand` reports honestly.
    cancelled_by_user: set[int] = set()

    guard = RunGuard()
    ondemand_concurrency = _ondemand_concurrency()
    ondemand_sem = asyncio.Semaphore(ondemand_concurrency)

    def _recover_ondemand() -> None:
        """Rows stranded by a prior process exit: re-queue anything still
        'pending' (never started) and fail anything still 'generating'
        (interrupted mid-pipeline; not safely resumable)."""
        for row in db.list_applications_for_recovery(conn, "pending"):
            input_ = (row.get("apply_url") or "").strip() or (row.get("description") or "").strip()
            if input_:
                _spawn(input_, row["job_id"], row["app_id"])
            else:
                db.update_application(
                    conn, row["app_id"], status="failed",
                    error="Could not recover the original input after a server restart. Please resubmit.")
        for row in db.list_applications_for_recovery(conn, "generating"):
            db.update_application(
                conn, row["app_id"], status="failed",
                error="Interrupted by a server restart. Please resubmit.", stage=None)

    @asynccontextmanager
    async def lifespan(_app):
        _recover_ondemand()
        # Applications already got this treatment; scheduled runs never did, so a restart
        # during a run left the profile reading as running for good and pinned the source
        # list to the last run that finished, however stale.
        db.close_interrupted_runs(conn)
        _app.state.scheduler = None
        if os.environ.get("JOBAGENT_SCHEDULER") == "1":
            _app.state.scheduler = build_scheduler(conn, output_root, guard)
            _app.state.scheduler.start()
        yield
        if _app.state.scheduler is not None:
            _app.state.scheduler.shutdown(wait=False)
        for f in list(fillers.values()):
            await f.close()
        await browser.close_shared()

    app = FastAPI(title="jobagent", lifespan=lifespan)
    app.state.guard = guard
    app.state.ondemand_concurrency = ondemand_concurrency

    def _register(app_id: int, task: asyncio.Task) -> None:
        """Track the task working on one application, so Cancel has something to stop.

        Keyed by application, because that is what the user is looking at when they give
        up on a pack. Removed on completion however it ends, so a stale entry can never
        make a finished row look cancellable.
        """
        tasks.add(task)
        running[app_id] = task
        task.add_done_callback(tasks.discard)
        task.add_done_callback(
            lambda t: running.pop(app_id, None) if running.get(app_id) is t else None)
        task.add_done_callback(lambda _t: cancelled_by_user.discard(app_id))

    async def _run(input_: str, job_id: int, app_id: int, note: str = "",
                   stop_after_scoring: bool = True, brief: bool = False,
                   level: str | None = None) -> None:
        try:
            async with ondemand_sem:
                # Stamped after the semaphore, not before: time spent queued behind other
                # packs is not time this one was working, and folding it in would poison
                # the typical-duration estimate every later run is measured against.
                db.update_application(conn, app_id, status="generating")
                db.mark_started(conn, app_id)
                # Before the pipeline, so the scorer, the tailorer and both critics all
                # see it on the first pass. Classified the same way a challenge is, so a
                # durable fact they mention here is kept for later jobs too.
                if note:
                    db.update_application(conn, app_id, stage="Reading your note")
                    await _record_note(app_id, note, input_)
                if brief:
                    await run_brief(input_, conn, output_root, job_id, app_id, level=level)
                else:
                    await run_ondemand(input_, conn, output_root, job_id, app_id,
                                       stop_after_scoring=stop_after_scoring)
        except asyncio.CancelledError:
            # Recorded here rather than in the endpoint because the pipeline may still
            # write a status after the cancel is requested, and the last write must be
            # the truthful one. Only when the user cancelled: the same exception arrives when
            # the loop tears down at shutdown, and `_recover_ondemand` reports that.
            if app_id in cancelled_by_user:
                db.update_application(conn, app_id, status="cancelled",
                                      error="Cancelled by you.", stage=None,
                                      stage_no=None, stage_total=None)
            raise
        except Exception as e:  # last-resort guard: row must never stay "pending"/"generating"
            db.update_application(conn, app_id, status="failed",
                                  error=sanitize(f"unexpected error: {e}"), stage=None)

    def _spawn(input_: str, job_id: int, app_id: int, note: str = "",
               stop_after_scoring: bool = True, brief: bool = False,
               level: str | None = None) -> None:
        _register(app_id, asyncio.create_task(
            _run(input_, job_id, app_id, note, stop_after_scoring, brief, level)))

    async def _record_note(app_id: int, note: str, ad_context: str) -> None:
        """Store a note they wrote about one ad as scoped evidence on its application.

        Failure here must never sink the pack: losing the note costs them a challenge
        round, while failing the whole run costs them the pack. `split_evidence` already
        falls back to one job-scoped claim, so this only catches the unexpected.
        """
        try:
            claims = await split_evidence(note, ad_context=ad_context[:300])
            for claim in claims:
                db.add_evidence(conn, claim["text"], application_id=app_id,
                                scope=claim["scope"])
            if any(c["scope"] == "career" for c in claims):
                _spawn_career_proposal()
        except Exception as e:  # noqa: BLE001 - a lost note must not cost them the pack
            logging.getLogger("jobagent.web").warning(
                "could not record the note for application %s: %s", app_id, e)

    async def _run_challenge(job_id: int, app_id: int, final_status_map: dict | None,
                             rescore: bool = True) -> None:
        try:
            async with ondemand_sem:
                db.mark_started(conn, app_id)
                await rerun_ondemand(conn, output_root, job_id, app_id,
                                     final_status_map=final_status_map, rescore=rescore)
        except asyncio.CancelledError:
            if app_id in cancelled_by_user:
                db.update_application(conn, app_id, status="cancelled",
                                      error="Cancelled by you.", stage=None,
                                      stage_no=None, stage_total=None)
            raise
        except Exception as e:  # last-resort guard: row must never stay "generating"
            db.update_application(conn, app_id, status="failed",
                                  error=sanitize(f"unexpected error: {e}"), stage=None)

    def _spawn_challenge(job_id: int, app_id: int, final_status_map: dict | None,
                         rescore: bool = True) -> None:
        _register(app_id, asyncio.create_task(
            _run_challenge(job_id, app_id, final_status_map, rescore)))

    async def _run_career_proposal() -> None:
        """Regenerate the pending proposal for career.md from everything still waiting.

        Regenerate rather than add: a proposal is a whole-file rewrite, so a second one
        generated against the same starting text would discard the first's work the
        moment both were approved. One pending proposal, always built from the current
        record plus every claim not yet in it or declined.
        """
        claims = db.pending_record_claims(conn)
        if not claims:
            return
        current = load_career()
        joined = "\n".join(f"- {c['text']}" for c in claims)
        try:
            proposed = await apply_career_addition(current, joined)
        except Exception as e:  # noqa: BLE001 - a failed proposal must not break anything
            logging.getLogger("jobagent.web").warning("career proposal failed: %s", e)
            db.replace_career_proposal(conn, proposed="", based_on=current,
                                       claim_ids=[c["id"] for c in claims],
                                       error=sanitize(str(e)))
            return
        db.replace_career_proposal(conn, proposed=proposed, based_on=current,
                                   claim_ids=[c["id"] for c in claims])

    def _spawn_career_proposal() -> None:
        task = asyncio.create_task(_run_career_proposal())
        tasks.add(task)
        task.add_done_callback(tasks.discard)

    @app.post("/api/packs")
    async def submit(req: PackRequest):
        entries, batch = _extract_entries(req)
        note = (req.note or "").strip()
        if req.brief:
            if batch:
                raise HTTPException(400, "a description is one CV, not a batch")
            if req.level is not None and req.level not in LEVELS:
                raise HTTPException(400, f"level must be one of {sorted(LEVELS)}")
            brief = entries[0]
            job_id = db.create_job(conn, title="(queued)", company="", location="",
                                   source="ondemand", apply_url="", description=brief)
            app_id = db.create_application(conn, job_id, "pending")
            _spawn(brief, job_id, app_id, note, stop_after_scoring=False, brief=True,
                   level=req.level)
            return {"application_id": app_id}
        created: list[tuple[str, int, int]] = []
        for entry in entries:
            is_url = entry.lower().startswith("http")
            job_id = db.create_job(conn, title="(queued)", company="", location="",
                                   source="ondemand", apply_url=entry if is_url else "",
                                   description="" if is_url else entry)
            app_id = db.create_application(conn, job_id, "pending")
            created.append((entry, job_id, app_id))
        for entry, job_id, app_id in created:
            _spawn(entry, job_id, app_id, note)
        ids = [app_id for _, _, app_id in created]
        return {"application_ids": ids} if batch else {"application_id": ids[0]}

    def _with_progress(row: dict) -> dict:
        """Add what a running pack needs to show real progress: how long this run has
        been going, and how long these usually take here. Both computed on read, so a
        page that polls sees the clock move without the pipeline writing on every tick."""
        if row["status"] in IN_FLIGHT_STATUSES:
            row["elapsed_seconds"] = db.elapsed_seconds(conn, row["id"])
            row["typical_seconds"] = db.typical_duration(conn)
        return row

    @app.get("/api/packs/{app_id}")
    async def get_pack(app_id: int):
        row = db.get_application(conn, app_id)
        if row is None:
            raise HTTPException(404)
        for raw, parsed in JSON_FIELDS.items():
            raw_val = row.pop(raw, None)
            row[parsed] = json.loads(raw_val) if raw_val else None
        return _with_progress(row)

    @app.get("/api/packs/{app_id}/cv.docx")
    async def get_docx(app_id: int):
        return _file(conn, app_id, "cv_path")

    @app.get("/api/packs/{app_id}/cv.pdf")
    async def get_pdf(app_id: int):
        return _file(conn, app_id, "pdf_path")

    def _letter(app_id: int) -> tuple[str, str]:
        row = db.get_application(conn, app_id)
        if not row or not (row.get("cover_letter") or "").strip():
            raise HTTPException(404, "this application has no cover letter yet")
        name = candidate_name()
        what = cv_masters._trim(re.sub(r'[\\/:*?"<>|]', "",
                                       f"{row.get('company') or ''} {row.get('title') or ''}").strip())
        stem = " - ".join(x for x in (name, "Cover letter", what) if x)
        return row["cover_letter"].strip() + "\n", stem

    def _download(body: bytes, filename: str, media_type: str) -> Response:
        quoted = urllib.parse.quote(filename)
        return Response(body, media_type=media_type, headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quoted}"})

    @app.get("/api/packs/{app_id}/letter.txt")
    async def get_letter_txt(app_id: int):
        text, stem = _letter(app_id)
        return _download(text.encode("utf8"), f"{stem}.txt", "text/plain; charset=utf-8")

    @app.get("/api/packs/{app_id}/letter.pdf")
    async def get_letter_pdf(app_id: int):
        text, stem = _letter(app_id)
        return _download(letter_pdf(text, title=stem), f"{stem}.pdf", "application/pdf")

    @app.get("/api/profiles")
    async def profiles_list():
        return db.list_profiles(conn)

    @app.post("/api/profiles")
    async def profiles_create(body: dict):
        try:
            pid = db.create_profile(conn, **body)
        except ValueError as e:
            raise HTTPException(400, str(e))
        sched = getattr(app.state, "scheduler", None)
        if sched is not None:
            sync_scheduler(sched, conn, output_root, guard)
        return {"id": pid}

    @app.put("/api/profiles/{pid}", status_code=204)
    async def profiles_update(pid: int, body: dict):
        try:
            db.update_profile(conn, pid, **body)
        except ValueError as e:
            raise HTTPException(400, str(e))
        sched = getattr(app.state, "scheduler", None)
        if sched is not None:
            sync_scheduler(sched, conn, output_root, guard)

    @app.get("/api/companies")
    async def companies_list():
        return db.list_companies(conn, active_only=False)

    @app.post("/api/companies")
    async def companies_create(body: dict):
        return {"id": db.create_company(conn, name=body["name"], ats_type=body["ats_type"],
                                        board_token=body["board_token"])}

    @app.post("/api/profiles/{pid}/run")
    async def profiles_run(pid: int):
        if db.get_profile(conn, pid) is None:
            raise HTTPException(404)
        if not app.state.guard.acquire(pid):
            return {"started": False, "reason": "already running"}

        async def _go():
            try:
                await run_profile(pid, conn, output_root)
            except asyncio.CancelledError:
                pass                                # stopped by them; the run is closed
            except Exception as e:  # noqa: BLE001 - visible in run log/errors, never crash loop
                logging.getLogger("jobagent.web").warning("run %s failed: %s", pid, e)
            finally:
                app.state.guard.release(pid)

        task = asyncio.create_task(_go())
        tasks.add(task)
        task.add_done_callback(tasks.discard)
        return {"started": True}

    @app.post("/api/profiles/{pid}/cancel")
    async def profiles_cancel(pid: int):
        """Stop a search that is running. Jobs already scored stay; the run is closed with
        "stopped by you"."""
        if db.get_profile(conn, pid) is None:
            raise HTTPException(404)
        return {"stopped": cancel_run(pid)}

    @app.get("/api/runs")
    async def runs_list(profile_id: int | None = None):
        names = {p["id"]: p["name"] for p in db.list_profiles(conn)}
        out = []
        for r in db.list_runs(conn, profile_id):
            r["counts"] = json.loads(r.pop("counts_json") or "{}")
            r["errors"] = json.loads(r.pop("errors_json") or "[]")
            # The picker labels a run by the profile that produced it. Without the name
            # a run is a bare number and a date, which is no help in choosing one.
            r["profile_name"] = names.get(r["profile_id"], "")
            r["running"] = not r.get("finished") and is_running(r["profile_id"])
            out.append(r)
        return out

    @app.get("/api/jobs/scored")
    async def jobs_scored(min_score: int = 0, profile_id: int | None = None,
                          run_id: str = "", include_handled: bool = False):
        """The jobs waiting on their decision.

        `run_id` is a run's id, or "pasted" for the links they put in themselves, or empty
        for everything. `include_handled` brings back the ones that already have a pack
        or that they have closed out, which are otherwise hidden: leaving a live "Build the
        pack" button on a job they had already applied to was half of why this screen was
        unreadable.
        """
        which: int | str | None = None
        if run_id == db.PASTED:
            which = db.PASTED
        elif run_id:
            # Rejected rather than ignored. A filter that silently matches everything is
            # how the profile_id parameter went unnoticed here for as long as it did.
            if not run_id.lstrip("-").isdigit():
                raise HTTPException(400, f"run_id must be a run's id or 'pasted': {run_id!r}")
            which = int(run_id)
        out = []
        for r in db.scored_jobs(conn, profile_id, min_score, run_id=which,
                                include_handled=include_handled):
            r["analysis"] = json.loads(r.pop("analysis_json") or "null")
            r["fit"] = json.loads(r.pop("fit_json") or "null")
            out.append(r)
        return out

    @app.get("/api/jobs/all")
    async def jobs_all(state: str | None = None, profile_id: int | None = None,
                       q: str = "", city: str = "", country: str = "", remote: str = "",
                       employment: str = "", min_salary: int | None = None,
                       limit: int = 100, offset: int = 0, sort: str = "rank",
                       direction: str = "desc"):
        """Everything fetched, ranked, including what the filters cut and what the analyse
        budget never reached. The scored list answers "what should I look at"; this
        answers "what did you throw away, and was that right"."""
        rows, total = db.list_all_jobs(
            conn, state=state, profile_id=profile_id, q=q, city=city, country=country,
            remote=remote, employment=employment, min_salary=min_salary,
            limit=min(limit, 500), offset=max(0, offset), sort=sort, direction=direction)
        for r in rows:
            r["fit"] = json.loads(r.pop("fit_json") or "null")
            try:
                r["rank_why"] = json.loads(r.get("rank_why") or "[]")
            except (json.JSONDecodeError, TypeError):
                r["rank_why"] = []
            r.pop("raw_json", None)  # never needed here and routinely 20kB
            r["description"] = (r.get("description") or "")[:400]
        return {"jobs": rows, "total": total, "offset": offset}

    @app.get("/api/jobs/facets")
    async def jobs_facets(profile_id: int | None = None, country: str = ""):
        """What the filters can be set to, and how many jobs each option would leave.
        `country` narrows the city list, so the two location filters agree."""
        return db.job_facets(conn, profile_id=profile_id, country=country)

    @app.post("/api/jobs/{job_id}/score")
    async def job_score(job_id: int):
        """Analyse and score one job they have picked out of the browse list by hand.

        The ranking decides where the automated budget goes; this is the override for
        when they look at the list and disagrees with it. Reuses the on-demand pipeline
        stopped after scoring, so the result is identical to one the run would produce.
        """
        job = db.get_job(conn, job_id)
        if job is None:
            raise HTTPException(404)
        app_id = db.latest_application_for_job(conn, job_id)
        if app_id is not None and db.get_application(conn, app_id)["status"] in IN_FLIGHT_STATUSES:
            raise HTTPException(409, "already running")
        # The stored ad text is what the run itself would have analysed. Falling back to
        # the link lets the pipeline refetch when a source gave us only a stub.
        input_ = (job.get("description") or "").strip() or (job.get("apply_url") or "").strip()
        if not input_:
            raise HTTPException(400, "this job has neither ad text nor a link to fetch")
        if app_id is None:
            app_id = db.create_application(conn, job_id, "pending")
        else:
            db.update_application(conn, app_id, status="pending", error="")
        _spawn(input_, job_id, app_id, stop_after_scoring=True)
        return {"status": "scoring", "application_id": app_id}

    def _queue_rows(*statuses: str) -> list[dict]:
        out = []
        for status in statuses:
            for r in db.list_applications_by_status(conn, status):
                for raw, parsed in JSON_FIELDS.items():
                    raw_val = r.pop(raw, None)
                    r[parsed] = json.loads(raw_val) if raw_val else None
                r["form_need"] = _form_need(r["id"])
                out.append(_with_progress(r))
        return out

    def _form_need(app_id: int) -> str:
        """What a form fill is waiting on them for (sign_in, verify, easy_apply, other), so
        Pending can say so without opening the row."""
        f = fillers.get(app_id)
        rep = apply_form.report(f) if f else (apply_form.saved_report(conn, app_id) or {})
        return rep.get("need", "") if rep.get("state") == "needs_you" else ""

    @app.get("/api/queue")
    async def queue_list(status: str = "queued"):
        return _queue_rows(status)

    @app.get("/api/home")
    async def home():
        """Everything Home shows, in one request. It used to make one per status (about
        fifteen), and fetched every scored job just to count them."""
        by_status = dict(conn.execute(
            "SELECT status, COUNT(*) FROM applications GROUP BY status").fetchall())
        n = lambda group: sum(by_status.get(s, 0) for s in group)  # noqa: E731
        review = sorted(_queue_rows(*HOME_REVIEW), key=lambda r: -r["id"])
        return {
            "counts": {
                "found": db.list_all_jobs(conn, limit=1)[1],
                "matched": len(db.scored_jobs(conn, None, 0, run_id=None, include_handled=False)),
                "to_review": n(HOME_REVIEW) + n(HOME_LATER),
                "sent": n(("applied",)),
                "interviews": n(HOME_INTERVIEW),
            },
            "review": review,
            "busy": _queue_rows(*HOME_BUSY),
        }

    @app.post("/api/applications/{app_id}/action")
    async def application_action(app_id: int, body: dict):
        row = db.get_application(conn, app_id)
        if row is None:
            raise HTTPException(404)
        action = body.get("action")
        if action not in ACTION_STATUS:
            raise HTTPException(400, f"unknown action: {action}")
        if action == "approve" and row["status"] not in APPROVABLE_FROM:
            raise HTTPException(400, f"cannot approve from status {row['status']}")
        if action == "applied" and row["status"] not in APPLIED_FROM:
            raise HTTPException(400, f"cannot mark applied from status {row['status']}")
        fields = {"status": ACTION_STATUS[action]}
        if body.get("notes"):
            fields["notes"] = body["notes"]
        db.update_application(conn, app_id, **fields)
        reason = (body.get("reason") or "").strip()
        if action == "reject" and reason:
            db.add_preference(
                conn, f"Rejected '{row['title']}' at {row['company']}: {reason}")
        return {"status": fields["status"]}

    @app.patch("/api/applications/{app_id}", status_code=204)
    async def application_patch(app_id: int, body: dict):
        row = db.get_application(conn, app_id)
        if row is None:
            raise HTTPException(404)
        fields = {k: body[k] for k in ("cover_letter", "notes", "status", "salary") if k in body and body[k] is not None}
        if "status" in fields and fields["status"] not in TRACKER_STATUSES:
            raise HTTPException(400, f"status not settable here: {fields['status']}")
        if fields:
            db.update_application(conn, app_id, **fields)
        # The link lives on the job, not the application, but this is the endpoint the
        # card already patches, and from where they are standing it is one job's details.
        if body.get("apply_url") is not None:
            try:
                db.set_apply_url(conn, row["job_id"], body["apply_url"])
            except ValueError as e:
                raise HTTPException(400, str(e))

    @app.get("/api/applications/{app_id}/salary")
    async def application_salary(app_id: int):
        """The suggestion under this job's salary box: the ad's figure when it gives one,
        otherwise an estimate, made once and kept. Never filled in for them."""
        row = db.get_application(conn, app_id)
        if row is None:
            raise HTTPException(404)
        if not row.get("analysis_json"):
            return {"advertised": "", "estimate": None}
        analysis = JobAnalysis.from_dict(json.loads(row["analysis_json"]))
        shown = salary_mod.advertised(analysis)
        if shown:
            return {"advertised": shown, "estimate": None}
        if row.get("salary_estimate"):
            return {"advertised": "", "estimate": json.loads(row["salary_estimate"])}
        try:
            est = await salary_mod.estimate(analysis, (db.get_job(conn, row["job_id"]) or {}).get("description") or "")
        except LLMError:
            est = {}
        if est:
            db.update_application(conn, app_id, salary_estimate=json.dumps(est))
        return {"advertised": "", "estimate": est or None}

    @app.post("/api/applications/{app_id}/language")
    async def application_language(app_id: int, body: dict):
        """Put this application's CV and letter into another language: "" follows the
        ad, a code such as "es" is their choice. Translates the finished pack as it is;
        nothing is written again. Takes up to a minute."""
        row = db.get_application(conn, app_id)
        if row is None:
            raise HTTPException(404)
        code = str(body.get("language") or "").strip().lower()
        if code and code not in translate.NAMES:
            raise HTTPException(400, f"language must be one of {sorted(translate.NAMES)}")
        if row["status"] in IN_FLIGHT_STATUSES:
            raise HTTPException(409, "Wait for it to finish first.")
        if not row.get("cv_path"):
            db.update_application(conn, app_id, language=code)
            return {"language": code}
        target = code or translate.detect((db.get_job(conn, row["job_id"]) or {}).get("description") or "")
        try:
            used = await relanguage(conn, app_id, target)
        except (EditError, LLMError) as e:
            raise HTTPException(502, f"It couldn't be translated: {sanitize(str(e))[:200]}")
        if not code:
            db.update_application(conn, app_id, language="")
        return {"language": used}

    @app.post("/api/applications/{app_id}/challenge")
    async def application_challenge(app_id: int, body: ChallengeRequest):
        row = db.get_application(conn, app_id)
        if row is None:
            raise HTTPException(404)
        text = (body.text or "").strip()
        if not text:
            raise HTTPException(400, "text must not be blank")
        # They are arguing about one ad, so their message mixes durable facts about their career
        # with remarks that are only true of this job ("their site says it is remote",
        # "for that salary I would commute"). Split and scope before storing: a job
        # remark filed as a career fact would show up in Profiles as something the system
        # knows about them and would reach the scorer for every unrelated job afterwards.
        ad_context = " at ".join(p for p in (row.get("title"), row.get("company")) if p)
        claims = await split_evidence(text, ad_context=ad_context)
        # Evidence is recorded unconditionally, even if the row turns out to be
        # busy below: the user's assertion should not be lost just because the
        # timing was unlucky, and it will feed the next re-run regardless.
        recorded = []
        for claim in claims:
            eid = db.add_evidence(conn, claim["text"], application_id=app_id,
                                  scope=claim["scope"])
            recorded.append((eid, claim))
        # A career fact is now proposed into the career record instead of into eight
        # separate master CVs. It already reaches this pack and every future one the
        # moment it is stored; the proposal is about making it permanent, and they accept
        # or rejects it on the Career record tab.
        if any(c["scope"] == "career" for c in claims):
            _spawn_career_proposal()
        if row["status"] in IN_FLIGHT_STATUSES:
            raise HTTPException(
                409,
                "this pack is already regenerating, wait for it to finish. "
                "your evidence was saved and will be used on the next run.")
        # A row that reached the queue via autorun (job source is not
        # "ondemand") belongs back on the Queued tab after a successful
        # re-run; a genuinely on-demand row belongs back on "ready". Read
        # this from the job's origin, not the application's current status,
        # since critics_unresolved/needs_manual look identical either way.
        final_status_map = None if row.get("source") == "ondemand" else {"ready": "queued"}
        db.update_application(conn, app_id, status="generating")
        _spawn_challenge(row["job_id"], app_id, final_status_map)
        return {"status": "regenerating", "claims": [c for _, c in recorded]}

    # ---- Filling in the application form, in a real browser ----------------------
    # One browser at a time: the saved sign-ins live in one Chrome profile, and Chrome
    # will not open a profile twice.
    fillers: dict[int, FormFiller] = {}

    @app.get("/api/applications/{app_id}/fill")
    async def fill_status(app_id: int):
        f = fillers.get(app_id)
        if f:
            return apply_form.report(f) | {"available": True}
        saved = apply_form.saved_report(conn, app_id) or {"state": "idle"}
        return saved | {"open": False, "available": browser.available()}

    @app.post("/api/applications/{app_id}/fill")
    async def fill_start(app_id: int, req: FillRequest | None = None):
        if not browser.available():
            raise HTTPException(400, "Filling in forms needs the browser add-on: "
                                     "pip install -e '.[browser]'")
        row = db.get_application(conn, app_id)
        if row is None:
            raise HTTPException(404)
        if not (row.get("apply_url") or "").startswith("http"):
            raise HTTPException(400, "Add the link to the ad first.")
        busy = [i for i, f in fillers.items() if i != app_id and f.is_open]
        if busy:
            other = db.get_application(conn, busy[0]) or {}
            what = " – ".join(x for x in (other.get("company"), other.get("title")) if x) or "another application"
            raise HTTPException(409, f"{what} still has the browser. Finish it or close its browser first: "
                                     "jobagent fills one application at a time.")
        f = fillers.get(app_id)
        if f and f.task and not f.task.done():
            raise HTTPException(409, "It is already filling this form.")
        resume = bool(f and f.is_open)
        if not resume:
            files = {}
            if row.get("pdf_path"):
                files["cv"] = Path(row["pdf_path"])
            if (row.get("cover_letter") or "").strip() and row.get("cv_path"):
                text, stem = _letter(app_id)
                letter = Path(row["cv_path"]).parent / f"{stem}.pdf"
                letter.write_bytes(letter_pdf(text, title=stem))
                files["letter"] = letter
            f = FormFiller(app_id, row["apply_url"], files)
            try:
                await f.open()
            except Exception as e:  # noqa: BLE001
                await f.close()
                raise HTTPException(500, f"The browser could not open the page: {sanitize(str(e))[:200]}")
            fillers[app_id] = f
        note = (req.note or "").strip() if req else ""
        mode = (req.mode if req else "fill") or "fill"
        if mode not in ("fill", "fill_submit", "submit"):
            raise HTTPException(400, "mode must be fill, fill_submit or submit")
        if mode == "submit" and not resume:
            raise HTTPException(400, "There is no filled form open to send. Fill it in first.")
        settings = apply_settings.load()
        # Their figure for this job wins over the general answer in Settings.
        f.settings = settings | {"submit": mode != "fill",
                                 "salary": (row.get("salary") or "").strip() or settings.get("salary", "")}
        f.submitted = False
        f.task = asyncio.create_task(apply_form.run_agent(
            f, conn, note=note, resume=resume, submit_now=mode == "submit"))
        tasks.add(f.task)
        f.task.add_done_callback(tasks.discard)
        return apply_form.report(f)

    @app.post("/api/applications/{app_id}/fill/stop")
    async def fill_stop(app_id: int):
        f = fillers.get(app_id)
        if f and f.task and not f.task.done():
            f.task.cancel()
        return {"ok": True}

    @app.post("/api/applications/{app_id}/fill/close")
    async def fill_close(app_id: int):
        f = fillers.pop(app_id, None)
        if f:
            await f.close()
            if f.state == "running":
                f.state = "stopped"
            apply_form.save_report(conn, f)
        return {"ok": True}

    # ---- Applying settings: what jobagent may do on its own ------------------------
    @app.get("/api/apply-settings")
    async def apply_settings_get():
        return {"settings": apply_settings.load(),
                "keychain": apply_settings.keychain_available(),
                "has_default_password": apply_settings.has_default_password(),
                "accounts": apply_settings.accounts(),
                "browser": browser.available()}

    @app.put("/api/apply-settings")
    async def apply_settings_put(body: dict):
        return {"settings": apply_settings.save(body)}

    @app.post("/api/apply-settings/password")
    async def apply_settings_password(body: PasswordRequest):
        """The default password, straight into the keychain. Never written to a file and
        never returned by any endpoint."""
        try:
            apply_settings.set_default_password(body.password or "")
        except RuntimeError as e:
            raise HTTPException(400, str(e))
        return {"has_default_password": apply_settings.has_default_password()}

    # ---- LinkedIn: their own search, with a button on every job --------------------
    async def _linkedin_add(ctx, payload: dict) -> dict:
        """One job they sent from LinkedIn: stored with its LinkedIn link, then read and
        scored like an ad they pasted. Never twice."""
        lid = linkedin_portal.job_id(payload.get("id"))
        if not lid:
            return {"ok": False, "message": "No job id"}
        url = linkedin_portal.VIEW.format(lid)
        if conn.execute("SELECT 1 FROM jobs WHERE apply_url = ?", (url,)).fetchone():
            return {"ok": True, "existing": True}
        desc = (payload.get("description") or "").strip()
        if len(desc) < 200:
            desc = await linkedin_portal.posting(ctx, lid)
        if len(desc) < 200:
            return {"ok": False, "message": "Open the job first, then add it"}
        card = "\n".join(line for line in (payload.get("card") or "").splitlines()
                         if not BUTTON_LABEL.match(line.strip()))
        text = f"{card.strip()}\n\n{desc}".strip()
        job_id = db.create_job(conn, title="(queued)", company="", location="",
                               source="linkedin", apply_url=url, description=text)
        app_id = db.create_application(conn, job_id, "pending")
        _spawn(text, job_id, app_id)
        return {"ok": True, "application_id": app_id}

    async def _linkedin_known(ids: list[str]) -> dict:
        out = {}
        for lid in ids[:100]:
            row = conn.execute(
                """SELECT a.status, an.fit_json FROM jobs j
                   LEFT JOIN applications a ON a.job_id = j.id
                   LEFT JOIN analyses an ON an.job_id = j.id
                   WHERE j.apply_url = ? ORDER BY an.id DESC LIMIT 1""",
                (linkedin_portal.VIEW.format(linkedin_portal.job_id(lid)),)).fetchone()
            if row is None:
                continue
            score = None
            try:
                score = (json.loads(row["fit_json"]) or {}).get("score") if row["fit_json"] else None
            except ValueError:
                pass
            out[lid] = f"In jobagent · {score}" if score is not None else "In jobagent"
        return out

    linkedin_portal.HANDLERS.update(add=_linkedin_add, known=_linkedin_known)

    @app.get("/api/linkedin/state")
    async def linkedin_state():
        return await linkedin_portal.state()

    @app.post("/api/linkedin/open")
    async def linkedin_open(body: dict | None = None):
        """LinkedIn's job search in jobagent's window. They sign in there if asked. A
        LinkedIn jobs address in the body reopens that page instead."""
        if not browser.available():
            raise HTTPException(400, "Needs the browser add-on: pip install -e '.[browser]'")
        try:
            await linkedin_portal.open_search(str((body or {}).get("url") or ""))
        except Exception as e:  # noqa: BLE001
            raise HTTPException(500, f"The browser could not open LinkedIn: {sanitize(str(e))[:200]}")
        return {"ok": True}

    @app.post("/api/applications/{app_id}/cancel")
    async def application_cancel(app_id: int):
        """Stop a pack that is running. Each model call is a real minute of their day and
        real subscription quota, so changing their mind must not mean waiting it out."""
        row = db.get_application(conn, app_id)
        if row is None:
            raise HTTPException(404)
        if row["status"] not in IN_FLIGHT_STATUSES:
            raise HTTPException(400, f"this pack is not running (status {row['status']})")
        task = running.get(app_id)
        if task is not None and not task.done():
            cancelled_by_user.add(app_id)
            task.cancel()
            return {"status": "cancelling"}
        # No live task: the row was stranded by a restart, or the task ended between the
        # status read and here. Either way the status is a lie, so correct it.
        db.update_application(conn, app_id, status="cancelled",
                              error="Cancelled by you.", stage=None,
                              stage_no=None, stage_total=None)
        return {"status": "cancelled"}

    @app.delete("/api/applications/{app_id}", status_code=204)
    async def application_delete(app_id: int):
        row = db.get_application(conn, app_id)
        if row is None:
            raise HTTPException(404)
        if row["status"] in IN_FLIGHT_STATUSES:
            raise HTTPException(
                409, "this pack is still running, wait for it to finish before deleting it")
        db.delete_application(conn, app_id)
        # The pack's own directory, and only that. Resolved and checked against the
        # output root before any removal, so a strange app_id can never walk out of it.
        app_dir = (output_root / str(app_id)).resolve()
        if app_dir.parent == output_root.resolve() and app_dir.is_dir():
            shutil.rmtree(app_dir, ignore_errors=True)

    async def _start_pack(app_id: int, note: str = "", level: str | None = None) -> dict:
        """Build the full pack for an application whose ad has already been scored.

        The one route into pack generation, whichever screen asked for it: the scored
        list, the on-demand page, or a plain retry of a pack that failed for reasons of
        its own. `rerun_ondemand` re-scores first, which costs one call and is worth it
        because a note added just now should move the score it is shown against.
        """
        row = db.get_application(conn, app_id)
        if row is None:
            raise HTTPException(404)
        if row["status"] in IN_FLIGHT_STATUSES:
            raise HTTPException(409, "this pack is already running, wait for it to finish")
        if not row.get("analysis_json"):
            # Reading the ad failed (a model call that came back empty, say). Retrying
            # means reading it again from what is stored: the ad's text, or its link.
            job = db.get_job(conn, row["job_id"]) or {}
            source_text = (job.get("description") or "").strip() or (job.get("apply_url") or "").strip()
            if not source_text:
                raise HTTPException(400, "this job has no ad text or link to read again")
            db.update_application(conn, app_id, status="pending", error="")
            _spawn(source_text, row["job_id"], app_id, note)
            return {"status": "pending", "application_id": app_id}
        if note:
            ad_context = " at ".join(p for p in (row.get("title"), row.get("company")) if p)
            await _record_note(app_id, note, ad_context)
        if level is not None and level not in LEVELS:
            raise HTTPException(400, f"level must be one of {list(LEVELS)}")
        final_status_map = None if row.get("source") == "ondemand" else {"ready": "queued"}
        db.update_application(conn, app_id, status="generating", error="",
                              **({"level": level} if level else {}))
        # Re-score only when they have just said something. Without a note the inputs are
        # identical to the pass that produced the score already on the card, so the call
        # would spend a full round trip to arrive at the same number.
        _spawn_challenge(row["job_id"], app_id, final_status_map, rescore=bool(note))
        return {"status": "generating", "application_id": app_id}

    @app.post("/api/applications/{app_id}/pack")
    async def application_pack(app_id: int, body: PackNoteRequest | None = None):
        """Turn a scored job into a full pack, optionally with something they have just
        remembered about it."""
        return await _start_pack(app_id, _note_of(body), body.level if body else None)

    @app.post("/api/jobs/{job_id}/pack")
    async def job_pack(job_id: int, body: PackNoteRequest | None = None):
        """Same, addressed by job, for a job an automated run scored and that therefore
        has no application row yet. Reuses an existing one rather than starting a second
        application for the same ad."""
        job = db.get_job(conn, job_id)
        if job is None:
            raise HTTPException(404)
        app_id = db.latest_application_for_job(conn, job_id)
        if app_id is None:
            app_id = db.create_application(conn, job_id, "scored")
        return await _start_pack(app_id, _note_of(body), body.level if body else None)

    async def _run_revision(job_id: int, app_id: int, instructions: list[str]) -> None:
        try:
            async with ondemand_sem:
                db.mark_started(conn, app_id)
                await revise_pack(conn, job_id, app_id, instructions)
        except asyncio.CancelledError:
            if app_id in cancelled_by_user:
                db.update_application(conn, app_id, status="cancelled",
                                      error="Cancelled by you.", stage=None,
                                      stage_no=None, stage_total=None)
            raise
        except Exception as e:  # last-resort guard: row must never stay "generating"
            db.update_application(conn, app_id, status="failed",
                                  error=sanitize(f"revision failed: {e}"), stage=None)

    @app.post("/api/applications/{app_id}/review")
    async def application_review(app_id: int, body: ReviewRequest):
        """What they decided about the reviewer notes. Nothing to change (every must-fix
        dismissed as fine, no suggestion ticked) closes the review without a model call.
        Anything to change starts one revision of the current draft."""
        row = db.get_application(conn, app_id)
        if row is None:
            raise HTTPException(404)
        if row["status"] in IN_FLIGHT_STATUSES:
            raise HTTPException(409, "this pack is still running, wait for it to finish")
        instructions = review_instructions(body.fix, body.apply)
        if not instructions:
            if row["status"] == "critics_unresolved":
                db.update_application(conn, app_id, status="ready")
            return {"status": db.get_application(conn, app_id)["status"], "revising": False}
        if not row.get("analysis_json") or not row.get("cv_path"):
            raise HTTPException(400, "there is no finished CV to revise")
        db.update_application(conn, app_id, status="generating", error="")
        _register(app_id, asyncio.create_task(
            _run_revision(row["job_id"], app_id, instructions)))
        return {"status": "generating", "revising": True}

    @app.post("/api/applications/{app_id}/regenerate")
    async def application_regenerate(app_id: int, body: LevelRequest | None = None):
        """Plain retry of a pack that failed for a reason having nothing to do with its
        content: a crashed model call, an export that could not run. Challenging the
        critics used to be the only route back into generation, which meant retrying
        required inventing something to say about the candidate. A level in the body
        changes the level it is made at; without one it keeps its own."""
        return await _start_pack(app_id, level=body.level if body else None)

    @app.get("/api/career")
    async def career_get():
        """The golden source, as written. Everything the system believes about them."""
        return {"text": load_career()}

    @app.put("/api/career", status_code=204)
    async def career_put(body: CareerRequest):
        """Replace it wholesale, for when they edit it themselves."""
        if body.based_on is not None and body.based_on.strip() != load_career().strip():
            raise HTTPException(
                409, "your career record changed since this page loaded it. Copy your "
                     "edits somewhere, reload the page, and make them again")
        try:
            save_career(body.text or "")
        except ValueError as e:
            raise HTTPException(400, str(e))
        if body.absorbed:
            db.mark_in_record(conn, body.absorbed)

    @app.get("/api/career/pending")
    async def career_pending():
        """The proposed edit to the record waiting for their answer, and the facts behind it.

        The proposal is written for them when they say something, not on request: they said they wanted to say a thing once and then accept or reject the change to the record."""
        proposal = db.get_career_proposal(conn)
        if proposal and proposal.get("proposed"):
            # The change, not the whole file. Approving an edit to the golden source
            # should mean reading what changed.
            proposal["diff"] = record_diff(proposal.get("based_on") or "",
                                           proposal["proposed"])
        return {"claims": db.pending_record_claims(conn), "proposal": proposal}

    @app.post("/api/career/proposal/accept", status_code=204)
    async def career_proposal_accept():
        proposal = db.get_career_proposal(conn)
        if proposal is None:
            raise HTTPException(404, "there is no proposed change to the record")
        if not proposal["proposed"]:
            raise HTTPException(400, proposal.get("error") or "the proposal could not be built")
        try:
            save_career(proposal["proposed"])
        except ValueError as e:
            raise HTTPException(400, str(e))
        db.mark_in_record(conn, proposal["claim_ids"])
        db.close_career_proposal(conn, proposal["id"], "accepted")

    @app.post("/api/career/proposal/reject", status_code=204)
    async def career_proposal_reject():
        """They are saying "do not put this in the permanent record", not "I did not do this".
        The facts still reach every score, critique and CV; they just stop asking."""
        proposal = db.get_career_proposal(conn)
        if proposal is None:
            raise HTTPException(404, "there is no proposed change to the record")
        db.set_record_state(conn, proposal["claim_ids"], db.RECORD_DECLINED)
        db.close_career_proposal(conn, proposal["id"], "rejected")

    @app.post("/api/career/proposal/retry", status_code=202)
    async def career_proposal_retry():
        """Rebuild it, for when it failed or they have edited the record underneath it."""
        if not db.pending_record_claims(conn):
            raise HTTPException(400, "the record already carries everything you have said")
        _spawn_career_proposal()

    @app.post("/api/career/add")
    async def career_add(body: CareerRequest):
        """Fold new information in by describing it, rather than editing the file.

        Returns the proposed record without saving. They see the change before it lands,
        because this file is the one thing everything else is judged against and a bad
        automatic edit to it would be invisible until a CV came out wrong."""
        text = (body.text or "").strip()
        if not text:
            raise HTTPException(400, "text must not be blank")
        try:
            proposed = await apply_career_addition(load_career(), text)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {"proposed": proposed, "current": load_career()}

    @app.get("/api/rubric")
    async def rubric():
        """The scoring components with their ranges, so the UI can label every bar with
        its maximum. Served rather than duplicated: they read "must haves +29" as a strong
        result when it is 29 out of 45, because the page never said out of what."""
        return {"components": score_components}

    @app.get("/api/insights")
    async def insights():
        return {"patterns": insights_mod.open_patterns(cluster_notes(db.critic_notes(conn)))}

    def _pattern(key: str) -> dict:
        for p in cluster_notes(db.critic_notes(conn)):
            if p["key"] == key:
                return p
        raise HTTPException(404, "That pattern is no longer showing.")

    @app.post("/api/insights/propose")
    async def insights_propose(body: InsightRequest):
        """One short, approvable fix for a recurring complaint. Cached: written once."""
        try:
            return await insights_mod.propose_fix(_pattern(body.key))
        except LLMError as e:
            raise HTTPException(502, f"No fix could be proposed: {sanitize(str(e))[:200]}")

    @app.post("/api/insights/apply")
    async def insights_apply(body: InsightRequest):
        """Approve the fix, as proposed or as they edited it. A rule goes straight into
        their writing rules; a fact goes through the career record's own review."""
        _pattern(body.key)
        fix = (body.fix or "").strip()
        if body.kind not in ("rule", "record") or not fix:
            raise HTTPException(400, "kind must be rule or record, with the fix text")
        if body.kind == "rule":
            insights_mod.add_rule(fix)
        else:
            db.add_evidence(conn, fix, scope="career")
            _spawn_career_proposal()
        insights_mod.mark(body.key, "applied", fix)
        return {"ok": True, "kind": body.kind}

    @app.post("/api/insights/dismiss")
    async def insights_dismiss(body: InsightRequest):
        _pattern(body.key)
        insights_mod.mark(body.key, "dismissed")
        return {"ok": True}

    @app.get("/api/evidence")
    async def evidence_list():
        return db.list_evidence(conn)

    @app.post("/api/evidence")
    async def evidence_add(body: ChallengeRequest):
        """Record something about their background without challenging a pack first.

        Until now the only way in was the Challenge box on a queue card, which meant a
        fact about their career could only be entered while arguing about one specific ad,
        and was then scoped to that ad. Everything entered here is career scope by
        construction: there is no ad in view for a remark to be about. It is still split
        into separate claims, because each one should be able to propose its own edit to
        the master CVs."""
        text = (body.text or "").strip()
        if not text:
            raise HTTPException(400, "text must not be blank")
        claims = await split_evidence(text)
        recorded = []
        for claim in claims:
            eid = db.add_evidence(conn, claim["text"], scope="career")
            recorded.append({"id": eid, "text": claim["text"], "scope": "career"})
        _spawn_career_proposal()
        return {"claims": recorded}

    @app.patch("/api/evidence/{evidence_id}", status_code=204)
    async def evidence_patch(evidence_id: int, body: dict):
        """Move a claim between scopes. The classifier is deliberately biased towards
        "job", so this is how a durable fact it played safe with gets promoted."""
        scope = body.get("scope")
        if scope not in db.EVIDENCE_SCOPES:
            raise HTTPException(400, f"scope must be one of {list(db.EVIDENCE_SCOPES)}")
        try:
            db.set_evidence_scope(conn, evidence_id, scope)
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.delete("/api/evidence/{evidence_id}", status_code=204)
    async def evidence_delete(evidence_id: int):
        db.delete_evidence(conn, evidence_id)

    # First run. The user uploads their CV; the model drafts the career record in the
    # background (one to three minutes); the user reviews it, and saving it also builds
    # their CV template. The draft is kept on disk so a restart does not lose it.
    draft_file = paths.data_dir() / "onboarding-draft.md"
    onboarding_state: dict = {"state": "ready" if draft_file.exists() else "idle", "error": None}

    async def _run_onboarding(cv_text: str, notes: str) -> None:
        try:
            draft = await onboarding.draft_career(cv_text, notes)
            draft_file.write_text(draft, encoding="utf8")
            onboarding_state.update(state="ready", error=None)
        except Exception as e:  # noqa: BLE001 - reported to the page, never raised
            onboarding_state.update(state="failed", error=sanitize(str(e)))

    @app.get("/api/setup")
    async def setup_status():
        return {"career": has_career(), "template": cv_masters.has_template(),
                "name": candidate_name() or None,
                "searches": len(db.list_profiles(conn)),
                "packs": conn.execute("SELECT COUNT(*) FROM applications").fetchone()[0]}

    @app.post("/api/onboarding/cv", status_code=202)
    async def onboarding_upload(body: UploadRequest):
        if onboarding_state["state"] == "working":
            raise HTTPException(409, "your CV is already being read; wait for it to finish")
        try:
            data = base64.b64decode(body.content_base64 or "", validate=False)
            cv_text = onboarding.extract_text(body.filename, data) if data else ""
        except onboarding.UploadError as e:
            raise HTTPException(400, str(e))
        except Exception as e:  # noqa: BLE001 - a malformed file is the user's to fix
            raise HTTPException(400, f"could not read the file: {sanitize(str(e))}")
        if not cv_text and len(body.notes.strip()) < 200:
            raise HTTPException(400, "upload your CV, or describe your experience in the notes box")
        onboarding_state.update(state="working", error=None)
        task = asyncio.create_task(_run_onboarding(cv_text, body.notes or ""))
        tasks.add(task)
        task.add_done_callback(tasks.discard)
        return {"state": "working"}

    @app.get("/api/onboarding")
    async def onboarding_status():
        draft = draft_file.read_text(encoding="utf8") if draft_file.exists() else None
        state = onboarding_state["state"]
        if state == "ready" and draft is None:
            state = "idle"
        return {"state": state, "draft": draft if state == "ready" else None,
                "error": onboarding_state["error"]}

    @app.post("/api/onboarding/accept", status_code=204)
    async def onboarding_accept(body: AcceptRequest):
        text = (body.text or "").strip()
        rec = onboarding.parse_record(text)
        if not rec.roles:
            raise HTTPException(400, "the record needs at least one role under '## Roles' "
                                     "(### Job title · Employer)")
        try:
            save_career(text)
        except ValueError as e:
            raise HTTPException(400, str(e))
        # Their own Word file, when they chose one, stays: only the standard design is
        # rebuilt from the record.
        if not own_template.is_own():
            try:
                build_template(rec, cv_masters.template_path())
            except EditError as e:
                raise HTTPException(400, sanitize(str(e)))
        ensure_rules_file()
        draft_file.unlink(missing_ok=True)
        onboarding_state.update(state="idle", error=None)

    @app.post("/api/onboarding/discard", status_code=204)
    async def onboarding_discard():
        draft_file.unlink(missing_ok=True)
        onboarding_state.update(state="idle", error=None)

    # The CV template: their own Word file, or the standard design built from the record.
    @app.get("/api/cv-template")
    async def cv_template_status():
        return own_template.status()

    @app.post("/api/cv-template")
    async def cv_template_upload(body: UploadRequest):
        try:
            data = base64.b64decode(body.content_base64 or "", validate=False)
        except Exception:  # noqa: BLE001 - a malformed upload is the user's to fix
            raise HTTPException(400, "the file could not be read; choose it again")
        if not data:
            raise HTTPException(400, "choose your CV's Word (.docx) file")
        try:
            own_template.install(data, body.filename)
        except own_template.TemplateError as e:
            raise HTTPException(400, str(e))
        return own_template.status()

    @app.post("/api/cv-template/standard")
    async def cv_template_standard():
        if not has_career():
            raise HTTPException(400, "save your career record first; the standard design is built from it")
        rec = onboarding.parse_record(load_career())
        dest = cv_masters.template_path()
        if dest.exists():
            shutil.copy2(dest, dest.parent / own_template.PREVIOUS)
        try:
            build_template(rec, dest)
        except EditError as e:
            raise HTTPException(400, sanitize(str(e)))
        own_template.mark_standard()
        return own_template.status()

    @app.get("/api/cv-template/file")
    async def cv_template_file():
        path = cv_masters.template_path()
        if not path.exists():
            raise HTTPException(404, "there is no CV template yet")
        return FileResponse(path, filename=path.name)

    # The phrase bank: approved wording written once from the career record, which quick
    # and balanced CVs are assembled from. Built in the background (a few minutes).
    bank_state: dict = {"building": False, "error": None}

    async def _run_bank_build() -> None:
        try:
            await phrase_bank.build_bank(evidence=db.career_evidence(conn))
            bank_state.update(error=None)
        except Exception as e:  # noqa: BLE001 - reported to the page
            bank_state.update(error=sanitize(str(e)))
        finally:
            bank_state["building"] = False

    @app.get("/api/bank")
    async def bank_get():
        stored = phrase_bank.load_bank()
        if bank_state["building"]:
            state = "building"
        elif bank_state["error"] and stored is None:
            state = "failed"
        else:
            state = phrase_bank.status()
        return {"state": state, "built": stored.get("built") if stored else None,
                "error": bank_state["error"],
                "counts": phrase_bank.counts(stored["bank"] if stored else None),
                "bank": stored["bank"] if stored else None}

    @app.post("/api/bank/build", status_code=202)
    async def bank_build():
        if not has_career():
            raise HTTPException(400, "save your career record first")
        if not bank_state["building"]:
            bank_state.update(building=True, error=None)
            task = asyncio.create_task(_run_bank_build())
            tasks.add(task)
            task.add_done_callback(tasks.discard)
        return {"state": "building"}

    @app.get("/")
    async def index():
        if (STATIC_DIST / "index.html").exists():
            # Never cached: it names the current build's hashed assets, and a stale copy
            # keeps showing the old interface after a rebuild.
            return FileResponse(STATIC_DIST / "index.html", headers={"Cache-Control": "no-cache"})
        return JSONResponse({"detail": "frontend not built"})

    if (STATIC_DIST / "assets").exists():
        app.mount("/assets", StaticFiles(directory=STATIC_DIST / "assets"))
    if (STATIC_DIST / "fonts").exists():
        app.mount("/fonts", StaticFiles(directory=STATIC_DIST / "fonts"))
    return app


def _file(conn, app_id: int, field: str) -> FileResponse:
    row = db.get_application(conn, app_id)
    if not row or not row.get(field) or not Path(row[field]).exists():
        raise HTTPException(404)
    return FileResponse(row[field], filename=Path(row[field]).name)


def main() -> None:
    import uvicorn
    # jobagent's own messages (warnings from runs, the browser bridge) in the server log.
    logging.basicConfig(level=logging.INFO, format="%(levelname)s:     %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    ensure_rules_file()
    # Saved searches run on their schedule unless JOBAGENT_SCHEDULER=0.
    if os.environ.get("JOBAGENT_SCHEDULER", "1") != "0":
        os.environ["JOBAGENT_SCHEDULER"] = "1"
    uvicorn.run(create_app(paths.db_path(), paths.output_dir()), host="127.0.0.1",
                port=int(os.environ.get("JOBAGENT_PORT", "8765")))
