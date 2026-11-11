import asyncio
import json
import logging
import sqlite3
from pathlib import Path

from jobagent import db
from jobagent.core import translate
from jobagent.core.analyze import JobAnalysis, analyze, analyze_brief, brief_as_ad
from jobagent.core import bank
from jobagent.core.compose import compose
from jobagent.core.llm import FAST, REVIEW
from jobagent.core.select import adapt, select
from jobagent.core.critics import authenticity_critique, recruiter_critique
from jobagent.core.fetch import FetchError, fetch_ad
from jobagent.core.letters import draft_cover_letter, fix_signoff, validate_writing_rules
from jobagent.core.llm import LLMError
from jobagent.core.sanitize import sanitize
from jobagent.core.score import score_fit
from jobagent.cv.compose import fit_to_budget, master_content, parse_template
from jobagent.cv.docx_edit import DocxPackage, EditError
from jobagent.cv.masters import copy_master, master_path, pick_region
from jobagent.cv.pdf import export_pdf, page_count

log = logging.getLogger(__name__)

MAX_CRITIC_ROUNDS = 2      # a third round cost as much again and rarely cleared the last note
MIN_PAGES = 2

# Steps a pack goes through, so the UI can say which one of how many. The review loop
# repeats, so the total is the best case and grows honestly if a second round is needed.
PRE_STEPS = 3          # read the ad, analyse the role, score the fit
STEPS_PER_ROUND = 3    # write, (re)write the letter if needed, review
POST_STEPS = 1         # export the PDF


def _total_steps(rounds: int = 1) -> int:
    return PRE_STEPS + STEPS_PER_ROUND * rounds + POST_STEPS


def _stage(conn, app_id, label, no, rounds=1, total=None):
    db.update_application(conn, app_id, stage=label, stage_no=no,
                          stage_total=total or _total_steps(rounds))


def _template_text(analysis: JobAnalysis) -> str:
    region = pick_region(analysis.country, analysis.remote_policy)
    return DocxPackage.load(master_path(analysis.role_family, region)).extract_text()


async def run_ondemand(url_or_text: str, conn: sqlite3.Connection, output_root: Path,
                       job_id: int, app_id: int, stop_after_scoring: bool = False,
                       level: str | None = None) -> int:
    """Read, analyse and score an ad for an existing job/application row pair, then
    (unless `stop_after_scoring`) build the CV and letter. Rows are updated in place."""
    writing = False   # a model failure after this point is the CV's, not the ad's
    is_url = url_or_text.strip().lower().startswith("http")
    try:
        steps = PRE_STEPS if stop_after_scoring else None
        _stage(conn, app_id, "Reading the ad", 1, total=steps)
        ad_text = await fetch_ad(url_or_text) if is_url else url_or_text
        _stage(conn, app_id, "Analysing the role", 2, total=steps)
        analysis = await analyze(ad_text)
        conn.execute("UPDATE jobs SET title = ?, company = ?, location = ?, description = ? WHERE id = ?",
                     (analysis.title, analysis.company, analysis.location, ad_text, job_id))
        conn.commit()

        master_text = _template_text(analysis)
        evidence = db.evidence_for_application(conn, app_id)
        _stage(conn, app_id, "Scoring the fit", 3, total=steps)
        fit = await score_fit(analysis, master_text, evidence=evidence)
        db.save_analysis(conn, job_id, json.dumps(analysis.to_dict()), json.dumps(fit.to_dict()))

        if stop_after_scoring:
            db.set_job_state(conn, job_id, "analyzed")
            db.update_application(conn, app_id, status="scored", stage=None,
                                  stage_no=None, stage_total=None,
                                  duration_seconds=db.elapsed_seconds(conn, app_id))
            return app_id

        writing = True
        await generate_pack(analysis, master_text, conn, output_root, job_id, app_id,
                            evidence=evidence, level=level)
        return app_id
    except FetchError as e:
        db.update_application(conn, app_id, status="failed", error=sanitize(str(e)), stage=None)
        return app_id
    except EditError as e:
        db.update_application(conn, app_id, status="cv_failed", error=sanitize(str(e)), stage=None)
        return app_id
    except LLMError as e:
        db.update_application(conn, app_id, status="cv_failed" if writing else "analysis_failed",
                              error=sanitize(str(e)), stage=None)
        return app_id


async def run_brief(brief: str, conn: sqlite3.Connection, output_root: Path,
                    job_id: int, app_id: int, level: str | None = None) -> int:
    """A CV for a kind of role rather than an ad: "a consultancy role". The description
    becomes a typical ad profile, and the CV and letter are written against it straight
    away. There is no fit score: scoring an imagined ad would only measure the guess."""
    writing = False
    try:
        _stage(conn, app_id, "Reading your description", 1)
        analysis = await analyze_brief(brief)
        ad_text = brief_as_ad(brief, analysis)
        conn.execute("UPDATE jobs SET title = ?, company = ?, location = '', description = ? WHERE id = ?",
                     (analysis.title, analysis.company, ad_text, job_id))
        conn.commit()
        db.save_analysis(conn, job_id, json.dumps(analysis.to_dict()), "null")
        master_text = _template_text(analysis)
        evidence = db.evidence_for_application(conn, app_id)
        writing = True
        await generate_pack(analysis, master_text, conn, output_root, job_id, app_id,
                            evidence=evidence, level=level)
        return app_id
    except EditError as e:
        db.update_application(conn, app_id, status="cv_failed", error=sanitize(str(e)), stage=None)
        return app_id
    except LLMError as e:
        db.update_application(conn, app_id, status="cv_failed" if writing else "analysis_failed",
                              error=sanitize(str(e)), stage=None)
        return app_id


async def rerun_ondemand(conn: sqlite3.Connection, output_root: Path,
                         job_id: int, app_id: int, final_status_map: dict | None = None,
                         rescore: bool = True, level: str | None = None) -> int:
    """Rebuild an application's CV and letter from its stored analysis, without fetching
    or analysing the ad again. `final_status_map` keeps the application in the lane it
    came from (e.g. {"ready": "queued"} for automated runs). `rescore=False` keeps the
    score on record, which is right when nothing about the inputs has changed."""
    row = db.get_application(conn, app_id)
    analysis_json = row.get("analysis_json") if row else None
    if not analysis_json:
        db.update_application(conn, app_id, status="failed",
                              error="no stored analysis to re-run against", stage=None)
        return app_id
    try:
        analysis = JobAnalysis.from_dict(json.loads(analysis_json))
        master_text = _template_text(analysis)
        evidence = db.evidence_for_application(conn, app_id)
        # A CV written from a description has no fit score, and a re-run keeps it that way.
        if rescore and row.get("fit_json") not in (None, "", "null"):
            _stage(conn, app_id, "Scoring the fit", 3)
            fit = await score_fit(analysis, master_text, evidence=evidence)
            db.save_analysis(conn, job_id, analysis_json, json.dumps(fit.to_dict()))
        await generate_pack(analysis, master_text, conn, output_root, job_id, app_id,
                            final_status_map=final_status_map, evidence=evidence,
                            level=level or row.get("level"))
        return app_id
    except EditError as e:
        db.update_application(conn, app_id, status="cv_failed", error=sanitize(str(e)), stage=None)
        return app_id
    except LLMError as e:
        # The ad was read long ago; a model failure here is in scoring or writing.
        db.update_application(conn, app_id, status="cv_failed", error=sanitize(str(e)), stage=None)
        return app_id


_PAGE_BUDGET: dict[str, int] = {}


def _page_budget(master: Path) -> int | None:
    """How many pages a generated CV may run to: the template's own length, and never
    less than two (a template built from a short CV is one page, and a tailored CV needs
    room to grow). Cached per template, since rendering takes a second or two."""
    key = f"{master}:{master.stat().st_mtime if master.exists() else 0}"
    if key not in _PAGE_BUDGET:
        _PAGE_BUDGET[key] = page_count(master)
    pages = _PAGE_BUDGET[key]
    return None if pages is None else max(pages, MIN_PAGES)


def _blocking(critiques: list) -> list[str]:
    """The notes that failed a round: recruiter notes marked blocking, authenticity
    overreach and too-much-stretch. Improvements are shown to the user but never fed
    back: fed back, they made every round rewrite the whole CV and invent something new."""
    out = []
    for c in critiques:
        mine = [n for n in c.notes
                if (c.critic == "recruiter" and n.startswith("blocking"))
                or (c.critic == "authenticity" and n.startswith(("overreach", "too much stretch")))]
        if not c.passed and not mine:
            mine = list(c.notes)
        out += mine
    return out


LEVELS = ("low", "mid", "high")
DEFAULT_LEVEL = "mid"


def _level(level: str | None) -> str:
    return level if level in LEVELS else DEFAULT_LEVEL


async def generate_pack(analysis, master_text, conn, output_root, job_id, app_id,
                        final_status_map=None, evidence=None, level=None) -> str:
    """Make the CV and letter at the chosen level:
    - "low": picked from the phrase bank by the review model; code checks only;
    - "mid": picked from the bank, headline and summary adapted to the ad, one review;
    - "high": written fresh from the whole career record and reviewed twice.
    """
    level = _level(level)
    db.update_application(conn, app_id, level=level)
    if level == "high":
        return await _generate_written(analysis, master_text, conn, output_root, job_id,
                                       app_id, final_status_map, evidence)
    return await _generate_from_bank(analysis, master_text, conn, output_root, job_id,
                                     app_id, final_status_map, evidence, level)


def _ad_text(conn, job_id) -> str:
    job = db.get_job(conn, job_id) or {}
    return job.get("description") or ""


async def _generate_from_bank(analysis, master_text, conn, output_root, job_id, app_id,
                              final_status_map, evidence, level) -> str:
    region = pick_region(analysis.country, analysis.remote_policy)
    app_dir = Path(output_root) / str(app_id)
    app_dir.mkdir(parents=True, exist_ok=True)
    master = master_path(analysis.role_family, region)
    template = parse_template(master)
    budget = _page_budget(master)
    rounds_max = 2 if level == "mid" else 1
    total = PRE_STEPS + 3 * rounds_max + POST_STEPS + 1

    stored = bank.load_bank()
    if stored is None or bank.status() != "ready":
        _stage(conn, app_id, "Preparing your phrase bank (once, a few minutes)", PRE_STEPS + 1,
               total=total)
        stored = await bank.build_bank(evidence=db.career_evidence(conn))
    the_bank = stored["bank"]
    ad = _ad_text(conn, job_id)
    if len(the_bank["roles"]) != len(template.roles):
        # A regional template with a different role list: the bank cannot be mapped onto
        # it, so this application is written fresh instead.
        return await _generate_written(analysis, master_text, conn, output_root, job_id,
                                       app_id, final_status_map, evidence)

    best = None
    blocking = None
    cv_path = None
    for i in range(rounds_max):
        n = PRE_STEPS + 2 + 3 * i
        suffix = "" if i == 0 else f", round {i + 1} of {rounds_max}"
        _stage(conn, app_id, f"Choosing from your phrase bank{suffix}", n, total=total)
        content, report = await select(analysis, the_bank, template, blocking=blocking)
        if level == "mid":
            _stage(conn, app_id, f"Fitting the summary to the ad{suffix}", n + 1, total=total)
            report += await adapt(content, analysis, master_text, evidence=evidence)
        cv_path = copy_master(analysis.role_family, region, analysis.company,
                              analysis.title, app_dir)
        dropped = fit_to_budget(template, content, cv_path, budget)
        report += [f"dropped to fit {budget} pages: {d[:60]!r}" for d in dropped]
        tailored_text = DocxPackage.load(cv_path).extract_text()
        _stage(conn, app_id, f"Writing the cover letter{suffix}", n + 2, total=total)
        letter = await draft_cover_letter(analysis, tailored_text, critique_notes=blocking,
                                          evidence=evidence, model=FAST, ad_text=ad)
        critiques = []
        if level == "mid":
            critiques = [await recruiter_critique(analysis, tailored_text, letter, evidence=evidence)]
        else:
            # The CV is approved phrases only, so the letter is the one place a Quick CV can
            # claim something the record does not say. One cheap check, one redraft if needed.
            check = await authenticity_critique(master_text, tailored_text, letter, evidence=evidence)
            unsupported = _blocking([check])
            if unsupported:
                _stage(conn, app_id, "Correcting the cover letter", n + 2, total=total)
                letter = await draft_cover_letter(analysis, tailored_text, critique_notes=unsupported,
                                                  evidence=evidence, model=FAST, ad_text=ad)
                report.append("cover letter redrafted: " + "; ".join(u[:80] for u in unsupported))
        problems = _blocking(critiques)
        if best is None or len(problems) <= best[0]:
            best = (len(problems), i + 1, cv_path.read_bytes(), letter,
                    [c.to_dict() for c in critiques], report, content.to_dict())
        if not problems:
            break
        blocking = problems

    problems, kept_round, docx_bytes, letter, critiques, report, content_dict = best
    cv_path.write_bytes(docx_bytes)
    _save_content(cv_path, content_dict)
    status = "ready" if problems == 0 else "critics_unresolved"
    letter = await _localise(conn, job_id, app_id, cv_path, letter, report, total)
    return _finish(conn, app_id, cv_path, letter, critiques, report, status, final_status_map,
                   f"assembled from your phrase bank ({level}), round {kept_round}", total)


CONTENT_FILE = "content.json"
# Report lines meaning a part of a revised draft was replaced by the master's wording.
DRAFT_LOST = ("missing from the draft", "summary kept from the master",
              "skills kept from the master", "no usable bullet")


def _load_content(cv_path) -> dict:
    try:
        return json.loads((Path(cv_path).parent / CONTENT_FILE).read_text(encoding="utf8"))
    except (OSError, ValueError):
        return {}


def _save_content(cv_path: Path, content: dict) -> None:
    """What the CV says, as structured content. A revision starts from this rather than
    from the Word file, so the model edits the draft instead of re-reading a page."""
    (Path(cv_path).parent / CONTENT_FILE).write_text(
        json.dumps(content, ensure_ascii=False, indent=1), encoding="utf8")


def review_instructions(fix: list[dict], apply: list[str]) -> list[str]:
    """Turn what they decided on the review screen into the list a revision works through:
    each must-fix note with their comment under it, then each suggestion they ticked."""
    out = []
    for item in fix:
        note = str(item.get("note") or "").strip()
        comment = str(item.get("comment") or "").strip()
        if note:
            out.append(note + (f"\n  The candidate says how: {comment}" if comment else ""))
    out += [f"Suggestion the candidate accepted: {n.strip()}" for n in apply if str(n).strip()]
    return out


async def revise_pack(conn: sqlite3.Connection, job_id: int, app_id: int,
                      instructions: list[str]) -> str:
    """One revision of a finished pack, driven by the candidate's own decisions on the
    reviewer notes. It edits the current draft, including any changes they made to the
    letter by hand, and changes nothing else. The writing model is the faster one: the
    hard judgement (what to change) has already been made by them. One accuracy check
    follows, because a revision can still reach for something the record does not say."""
    row = db.get_application(conn, app_id)
    analysis = JobAnalysis.from_dict(json.loads(row["analysis_json"]))
    region = pick_region(analysis.country, analysis.remote_policy)
    master = master_path(analysis.role_family, region)
    template = parse_template(master)
    master_text = _template_text(analysis)
    evidence = db.evidence_for_application(conn, app_id)
    old_cv = Path(row["cv_path"])
    stored = old_cv.parent / CONTENT_FILE
    if stored.exists():
        previous = json.loads(stored.read_text(encoding="utf8"))
    else:
        # Packs written before content was kept: read the structure back off the page.
        # The page text was tried first and the model returned no roles at all, so every
        # section fell back to the master and the tailoring was lost.
        previous = master_content(parse_template(old_cv)).to_dict()
    old_text = DocxPackage.load(old_cv).extract_text()
    old_bytes = old_cv.read_bytes()
    previous["letter"] = row.get("cover_letter") or ""
    ad = _ad_text(conn, job_id)
    total = 3
    _stage(conn, app_id, "Making your changes", 1, total=total)
    content, letter, report, _raw = await compose(
        analysis, template, master_text, evidence=evidence, previous=previous,
        blocking=instructions, ad_text=ad, model=FAST, extra_source=old_text)
    cv_path = copy_master(analysis.role_family, region, analysis.company, analysis.title,
                          old_cv.parent)
    if any(LOST in r for r in report for LOST in DRAFT_LOST):
        # Part of the CV came back unusable and was filled in from the master: the
        # tailoring would be lost. Keep the CV exactly as it was; the letter still changes.
        cv_path.write_bytes(old_bytes)
        report = ["the CV revision came back incomplete, so your CV was left as it was"]
    else:
        dropped = fit_to_budget(template, content, cv_path, _page_budget(master))
        report += [f"dropped to fit the page: {d[:60]!r}" for d in dropped]
        _save_content(cv_path, content.to_dict())
    tailored_text = DocxPackage.load(cv_path).extract_text()
    if not letter or validate_writing_rules(letter):
        letter = await draft_cover_letter(analysis, tailored_text, critique_notes=instructions,
                                          evidence=evidence, ad_text=ad)
    _stage(conn, app_id, "Checking it against your record", 2, total=total)
    auth = await authenticity_critique(master_text, tailored_text, letter, evidence=evidence)
    status = "ready" if not _blocking([auth]) else "critics_unresolved"
    letter = await _localise(conn, job_id, app_id, cv_path, letter, report, total)
    return _finish(conn, app_id, cv_path, letter, [auth.to_dict()], report, status, None,
                   "revised with your decisions: " + " | ".join(i.replace("\n", " ")[:160] for i in instructions), total)


async def _localise(conn, job_id, app_id, cv_path, letter, report, total_steps) -> str:
    """The last step before the PDF: the finished CV and letter in the ad's language when
    it differs from the master's. Written and reviewed in the master's language, so every
    check compared like with like; translated here, with a copy in the master's language
    kept beside it. Their choice on the application ("es", "en") wins over the ad's."""
    row = db.get_application(conn, app_id) or {}
    target = (row.get("language") or "").strip() or translate.detect(_ad_text(conn, job_id))
    master_lang = translate.detect(DocxPackage.load(cv_path).extract_text())
    if not target or not master_lang or target == master_lang:
        return letter
    cv_path = Path(cv_path)
    original = translate.original_copy(cv_path, master_lang)
    original.write_bytes(cv_path.read_bytes())
    translate.letter_copy(cv_path, master_lang).write_text(letter or "", encoding="utf8")
    _stage(conn, app_id, f"Translating into {translate.name(target)}", total_steps, total=total_steps)
    try:
        report += await translate.translate_cv(cv_path, original, target, _load_content(cv_path))
        letter = await translate.translate_letter(letter, target)
    except (LLMError, EditError) as e:
        # A failed translation leaves the pack in the master's language, and says so.
        cv_path.write_bytes(original.read_bytes())
        report.append(f"not translated into {translate.name(target)}: {sanitize(str(e))[:120]}")
        return letter
    report.append(f"translated into {translate.name(target)}; the {translate.name(master_lang)} "
                  f"version is kept as {original.name}")
    return letter


def _finish(conn, app_id, cv_path, letter, critiques, report, status, final_status_map,
            applied: str, total_steps: int) -> str:
    letter = fix_signoff(letter)
    status = (final_status_map or {}).get(status, status)
    pdf_error = ""
    pdf_path = None
    _stage(conn, app_id, "Exporting the PDF", total_steps, total=total_steps)
    try:
        pdf = export_pdf(cv_path)
        pdf_path = str(pdf) if pdf else None
    except EditError as e:
        pdf_error = sanitize(f"PDF export failed: {e}")
    db.update_application(
        conn, app_id, status=status, cv_path=str(cv_path), pdf_path=pdf_path,
        cover_letter=letter, critiques_json=json.dumps(critiques),
        tailoring_json=json.dumps({"applied": [applied], "failed": report}),
        error=pdf_error, stage=None, stage_no=None, stage_total=None,
        duration_seconds=db.elapsed_seconds(conn, app_id))
    return status


async def _generate_written(analysis, master_text, conn, output_root, job_id, app_id,
                            final_status_map=None, evidence=None) -> str:
    """Write the CV and letter from the career record, then review them. A failed round
    is revised with its blocking notes only, and the best round is the one kept."""
    region = pick_region(analysis.country, analysis.remote_policy)
    app_dir = Path(output_root) / str(app_id)
    app_dir.mkdir(parents=True, exist_ok=True)
    master = master_path(analysis.role_family, region)
    template = parse_template(master)
    budget = _page_budget(master)

    ad = _ad_text(conn, job_id)
    best = None          # (problems, round, docx bytes, letter, critiques, report)
    previous = blocking = None
    cv_path = None
    i = 0
    for i in range(MAX_CRITIC_ROUNDS):
        round_no = i + 1
        base = PRE_STEPS + STEPS_PER_ROUND * i
        suffix = "" if round_no == 1 else f", round {round_no} of {MAX_CRITIC_ROUNDS}"
        verb = "Writing" if previous is None else "Revising"
        _stage(conn, app_id, f"{verb} the CV and letter{suffix}", base + 1, round_no)
        content, letter, report, _raw = await compose(
            analysis, template, master_text, evidence=evidence,
            previous=previous, blocking=blocking, ad_text=ad)
        cv_path = copy_master(analysis.role_family, region, analysis.company,
                              analysis.title, app_dir)
        dropped = fit_to_budget(template, content, cv_path, budget)
        report += [f"dropped to fit {budget} pages: {d[:60]!r}" for d in dropped]
        tailored_text = DocxPackage.load(cv_path).extract_text()

        # The letter was written for the draft. If a claim was refused or a bullet went to
        # fit the page, it may mention something the CV no longer carries.
        if report or not letter or validate_writing_rules(letter):
            _stage(conn, app_id, f"Rewriting the cover letter{suffix}", base + 2, round_no)
            letter = await draft_cover_letter(analysis, tailored_text,
                                              critique_notes=blocking or None, evidence=evidence,
                                              ad_text=ad)
        _stage(conn, app_id, f"Reviewing{suffix}", base + 3, round_no)
        # The two reviews are independent, so they run side by side.
        rec, auth = await asyncio.gather(
            recruiter_critique(analysis, tailored_text, letter, evidence=evidence),
            authenticity_critique(master_text, tailored_text, letter, evidence=evidence))
        critiques = [rec, auth]
        problems = _blocking(critiques)
        if best is None or len(problems) <= best[0]:
            best = (len(problems), round_no, cv_path.read_bytes(), letter,
                    [c.to_dict() for c in critiques], report, content.to_dict())
        if rec.passed and auth.passed:
            break
        previous = {**content.to_dict(), "letter": letter}
        blocking = problems

    problems, kept_round, docx_bytes, letter, critiques, report, content_dict = best
    cv_path.write_bytes(docx_bytes)
    _save_content(cv_path, content_dict)
    status = "ready" if problems == 0 else "critics_unresolved"
    status = (final_status_map or {}).get(status, status)
    rounds = i + 1
    if kept_round != rounds:
        report = report + [f"kept round {kept_round} of {rounds}: it had the fewest blocking problems"]

    letter = await _localise(conn, job_id, app_id, cv_path, letter, report, _total_steps(rounds))
    pdf_error = ""
    pdf_path = None
    _stage(conn, app_id, "Exporting the PDF", _total_steps(rounds), rounds)
    try:
        pdf = export_pdf(cv_path)
        pdf_path = str(pdf) if pdf else None
    except EditError as e:
        pdf_error = sanitize(f"PDF export failed: {e}")

    db.update_application(
        conn, app_id, status=status, cv_path=str(cv_path), pdf_path=pdf_path,
        cover_letter=fix_signoff(letter), critiques_json=json.dumps(critiques),
        tailoring_json=json.dumps({"applied": [f"written from the career record, round {kept_round}"],
                                   "failed": report}),
        error=pdf_error, stage=None, stage_no=None, stage_total=None,
        duration_seconds=db.elapsed_seconds(conn, app_id))
    return status


async def relanguage(conn: sqlite3.Connection, app_id: int, target: str) -> str:
    """Put a finished pack into another language without writing it again: translated
    from the copy in the master's language, never from a translation, or put back to that
    copy when `target` is the master's own language. Returns the language it ends in."""
    row = db.get_application(conn, app_id) or {}
    if not row.get("cv_path"):
        raise EditError("this application has no CV yet")
    cv_path = Path(row["cv_path"])
    master_lang, original, letter_file = translate.originals(cv_path)
    if original is None:
        master_lang = translate.detect(DocxPackage.load(cv_path).extract_text())
        if not master_lang:
            raise EditError("could not tell what language this CV is in")
        original = translate.original_copy(cv_path, master_lang)
        original.write_bytes(cv_path.read_bytes())
        letter_file = translate.letter_copy(cv_path, master_lang)
        letter_file.write_text(row.get("cover_letter") or "", encoding="utf8")
    master_letter = letter_file.read_text(encoding="utf8") if letter_file and letter_file.exists() else (row.get("cover_letter") or "")
    cv_path.write_bytes(original.read_bytes())
    letter = master_letter
    notes: list[str] = []
    if target and target != master_lang:
        notes = await translate.translate_cv(cv_path, original, target, _load_content(cv_path))
        letter = await translate.translate_letter(master_letter, target)
    pdf = export_pdf(cv_path)
    tailoring = json.loads(row.get("tailoring_json") or "{}") if row.get("tailoring_json") else {}
    tailoring.setdefault("failed", [])
    tailoring["failed"] = [n for n in tailoring["failed"] if not n.startswith(
        ("number missing", "left untranslated", "dropped to fit", "the ", "page count", "translated into"))] + notes
    db.update_application(conn, app_id, language=target or master_lang, cover_letter=fix_signoff(letter),
                          pdf_path=str(pdf) if pdf else row.get("pdf_path"),
                          tailoring_json=json.dumps(tailoring))
    return target or master_lang
