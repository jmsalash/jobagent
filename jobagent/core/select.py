"""Assemble a CV for one job from the phrase bank (see jobagent/core/bank.py).

The model returns ids, never text, so nothing it says can reach the page except approved
phrases. At the "mid" level a second call adapts the headline and summary to the ad; that
text goes through the same checks as a freshly written CV.
"""
import json

from jobagent.core.analyze import JobAnalysis
from jobagent.core.career import career_block, load_career
from jobagent.core.compose import (HEADLINE_PT, MAX_SUMMARY_PARAS, Sources, _clean,
                                   _page_problem)
from jobagent.core.llm import FAST, LONG_TIMEOUT, REVIEW, ask_json
from jobagent.core.rules import rules_block
from jobagent.cv.compose import Bullet, CVContent, RoleContent, Template
from jobagent.cv.measure import ARIAL_BOLD, _width

MAX_SKILLS = 5
MAX_BULLETS = 4

SELECT_SYSTEM = """You assemble a two-page CV for ONE job ad by choosing from the
candidate's phrase bank. You never write text: you return the ids of approved phrases.

Choose:
- headline: the id of the headline that fits this ad best.
- summary: the id of the summary that leads with what this ad most wants.
- skills: four or five skills-line ids, the ad's must-haves first.
- live_projects: false unless the ad is about dashboards, BI or analytics.
- roles: one entry per role, SAME ORDER as the bank, none skipped. For each, an optional
  scope id (or null) and one to four bullet ids, most relevant first. Recent and relevant
  roles get three or four; old or unrelated roles get one. Never pick two bullets that say
  the same thing (the bank has short and long variants of the same achievement).
The page holds about 20 bullets in total. Prefer bullets whose tags match the ad's
must-haves, and keep at least one bullet for every role.

Return ONLY JSON: {"headline": str, "summary": str, "skills": [str], "live_projects": bool,
"roles": [{"scope": str|null, "bullets": [str]}]}"""

ADAPT_SYSTEM = """You adapt the headline and summary of a CV to ONE job ad. You are given
the ones picked from the candidate's phrase bank, the career record and the ad. Keep their
facts and most of their wording; bring forward what this ad asks for, using the ad's own
terms only where the record supports them, and at most two of them: never copy the ad's
phrases wholesale ("operating in ambiguity", "complex initiatives"). Never mention work
model, location, availability, relocation, right to work or sponsorship. Headline: two or three short titles in
CAPITALS joined by "  ·  ", no longer than the one given, only titles the roles evidence.
Summary: one or two short paragraphs, 70 to 100 words in total, no "I" or "my". Every
number must come from the record. Never use the em dash character, and none of:
spearheaded, leveraged, drove, orchestrated, passionate, proven track record,
cutting-edge, seamless, robust, dynamic, synergy, results-driven.
Return ONLY JSON: {"headline": str, "summary": [str]}"""


def bank_text(bank: dict) -> str:
    """The bank as the selector reads it: ids, text and tags, compact."""
    lines = ["HEADLINES"] + [f"{h['id']}: {h['text']}  [{h.get('angle', '')}]" for h in bank["headlines"]]
    lines += ["", "SUMMARIES"] + [f"{s['id']} [{s.get('angle', '')}]: {' '.join(s['paragraphs'])}"
                                  for s in bank["summaries"]]
    lines += ["", "SKILLS"] + [f"{k['id']}: {k['label']}: {k['text']}" for k in bank["skills"]]
    for i, r in enumerate(bank["roles"]):
        lines += ["", f"ROLE {i}: {r['title']} · {r['company']} · {r['dates']}"]
        lines += [f"  {c['id']} (scope): {c['text']}" for c in r["scopes"]]
        lines += [f"  {b['id']}: {b['text']}  [{', '.join(b.get('tags', []))}]" for b in r["bullets"]]
    return "\n".join(lines)


def _ad(analysis: JobAnalysis) -> str:
    return f"THE JOB AD (analysed):\n{json.dumps(analysis.to_dict(), indent=1)}"


def assemble(choice: dict, bank: dict, t: Template) -> tuple[CVContent, list[str]]:
    """Turn the selector's ids into content. Unknown ids are ignored; anything missing
    falls back to the bank's first (the template's own) phrase."""
    report: list[str] = []
    choice = choice if isinstance(choice, dict) else {}
    by_id = {h["id"]: h for h in bank["headlines"]}
    headline = by_id.get(choice.get("headline"), bank["headlines"][0])["text"]
    sums = {s["id"]: s for s in bank["summaries"]}
    summary = sums.get(choice.get("summary"), bank["summaries"][0])["paragraphs"]
    skill_by_id = {k["id"]: k for k in bank["skills"]}
    skills = [(skill_by_id[k]["label"], skill_by_id[k]["text"])
              for k in dict.fromkeys(choice.get("skills") or []) if k in skill_by_id][:MAX_SKILLS]
    if len(skills) < 3:
        report.append("skills: too few valid picks, the template's lines used")
        skills = [(k["label"], k["text"]) for k in bank["skills"][:MAX_SKILLS]]

    picked_roles = choice.get("roles") or []
    roles = []
    for i, r in enumerate(bank["roles"]):
        pr = picked_roles[i] if i < len(picked_roles) and isinstance(picked_roles[i], dict) else {}
        scope_by_id = {c["id"]: c["text"] for c in r["scopes"]}
        scope = scope_by_id.get(pr.get("scope")) if pr.get("scope") else None
        b_by_id = {b["id"]: b["text"] for b in r["bullets"]}
        ids = [b for b in dict.fromkeys(pr.get("bullets") or []) if b in b_by_id][:MAX_BULLETS]
        if not ids:
            report.append(f"{r['company']}: no valid bullet picked, the first one used")
            ids = [r["bullets"][0]["id"]]
        # Earlier picks matter more: the first two stay, later ones go first if the page overflows.
        bullets = [Bullet(b_by_id[b], b, 1 if n < 2 else 2 if n < 3 else 3) for n, b in enumerate(ids)]
        roles.append(RoleContent(scope, bullets))
    return CVContent(headline=headline, summary=list(summary), skills=skills, roles=roles,
                     live_projects=bool(choice.get("live_projects")) and t.live_projects_xml is not None), report


async def select(analysis: JobAnalysis, bank: dict, t: Template,
                 blocking: list[str] | None = None) -> tuple[CVContent, list[str]]:
    # The bank first: identical for every job, so it can be served from the prompt cache.
    prompt = "THE PHRASE BANK:\n" + bank_text(bank) + "\n\n" + _ad(analysis)
    if blocking:
        prompt += ("\n\nA reviewer found these problems with your previous choice; choose "
                   "again so they are fixed:\n" + "\n".join(f"- {n}" for n in blocking))
    choice = await ask_json(SELECT_SYSTEM, prompt, timeout=LONG_TIMEOUT, model=REVIEW)
    return assemble(choice, bank, t)


async def adapt(content: CVContent, analysis: JobAnalysis, master_text: str,
                evidence: list[str] | None = None) -> list[str]:
    """Adapt the headline and summary to the ad, in place. Returns what was refused."""
    prompt = (career_block() + rules_block() + "\n\nPICKED HEADLINE:\n" + content.headline
              + "\n\nPICKED SUMMARY:\n" + "\n\n".join(content.summary) + "\n\n" + _ad(analysis))
    data = await ask_json(ADAPT_SYSTEM, prompt, timeout=LONG_TIMEOUT, model=FAST)
    data = data if isinstance(data, dict) else {}
    sources = Sources(load_career(), evidence, master_text)
    report = []
    headline = _clean(data.get("headline"))
    limit = _width(content.headline, HEADLINE_PT, ARIAL_BOLD) * 1.02
    if headline and "  ·  " in headline and not _page_problem(headline, sources) \
            and _width(headline, HEADLINE_PT, ARIAL_BOLD) <= limit:
        content.headline = headline
    elif headline:
        report.append(f"adapted headline refused: {headline[:50]!r}")
    summary = [_clean(p) for p in (data.get("summary") or []) if _clean(p)][:MAX_SUMMARY_PARAS]
    bad = [p for s in summary if (p := _page_problem(s, sources))]
    if summary and not bad:
        content.summary = summary
    elif summary:
        report.append(f"adapted summary refused: {bad[0]}")
    return report
