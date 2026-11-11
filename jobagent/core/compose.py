"""Write a CV for one job ad from the whole career record (see jobagent/cv/compose.py).

The model writes the content: headline, summary, skills, a scope line and bullets per
role, each bullet carrying the record sentence it comes from. Code then checks every claim
before it can reach the page, because writing freely from a long record is exactly where a
model invents:
- a bullet's `source` must be found, verbatim, in the career record, the user's notes, or
  the template CV; a bullet that cannot be traced is dropped;
- every number on the page (dates, team sizes, counts, money) must appear in those
  sources; a line carrying a number they do not contain is dropped or falls back to the
  template's own wording;
- the banned words, the em dash and annotations that leak into drafts are refused.
Role headers, education, the name and contact lines are never written by the model.
"""
import json
import re

from jobagent.core.analyze import JobAnalysis
from jobagent.core.career import career_block, load_career
from jobagent.core.evidence import evidence_block
from jobagent.core.letters import AD_CHARS, SYSTEM as LETTER_SYSTEM, fix_signoff, signoff_name
from jobagent.core.llm import LONG_TIMEOUT, ask_json
from jobagent.core.rules import LLM_TELLS, banned_on_page, rules_block
from jobagent.cv.compose import Bullet, CVContent, RoleContent, Template, master_content
from jobagent.cv.measure import ARIAL_BOLD, _width

MAX_BULLETS_PER_ROLE = 4
MAX_SKILLS = 6
MAX_SUMMARY_PARAS = 2
MAX_SKILL_CHARS = 200
HEADLINE_PT = 11

SYSTEM = """You write the candidate's CV for ONE job ad, from their complete career record.
The record holds everything they have done. A CV is two pages, so your job is to choose
what matters for THIS ad and say it well; leaving true things out is expected.

You are given the fixed role list (title, employer, dates). You do not write role headers,
education, the name or contact details: those are fixed. You write:
- headline: one line in capitals with "  ·  " between two or three short titles, e.g.
  "DATA ENGINEER  ·  ANALYTICS LEAD  ·  CONSULTANT", and never longer than the template's
  own headline. Only titles the roles evidence. A title the record cannot evidence fails
  review.
- summary: one or two short paragraphs, 70 to 100 words in total. Lead with what this ad
  most wants that the candidate has genuinely done. No "I" or "my".
- skills: four or five labelled lines, {"label", "text"}. The label is one to three words
  ("Machine learning", "Cloud & data", "Leadership"); the text is a plain list, at most
  150 characters, never a sentence. Put the ad's must-haves first. Languages are added
  for you; do not write them.
- live_projects: false unless the ad is about dashboards, BI or analytics.

SPACE. The page is full at about: summary 5 printed lines, skills 7 lines, and 20 bullets
of which most fit on one line (about 105 characters). Write to that budget. If the page
still overflows, code drops priority-3 bullets first, then priority-2, from the oldest
roles, so mark what this ad needs most as priority 1.
- roles: one entry per role in the list, SAME ORDER, none skipped. Each has "scope" (one
  plain line saying what the company or team was, or null) and one to four "bullets".
  Spend bullets where this ad cares: recent and relevant roles get three or four, old or
  unrelated roles get one.

Every bullet is {"text", "source", "priority"}:
- source: a phrase of at least six words copied EXACTLY, character for character, from the
  career record (or the candidate's notes, or the template CV) that the bullet is based
  on. It is checked by code and a bullet whose source is not found is thrown away.
- priority: 1 = must stay, 2 = useful, 3 = first to drop if the page overflows.

STYLE: one idea per bullet, at most two lines (about 200 characters), opening with a plain
past-tense verb (Built, Led, Trained, Taught, Secured); the scale or the result at the end
where the record has one; plain words over jargon; tools only where the ad asks for them;
no "I" or "my".
KEYWORDS: for each must-have term the record genuinely supports, use the ad's own spelling
two or three times across the page (summary, a skills line, the role where it happened).
Where the ad abbreviates, write both once, e.g. "Amazon Web Services (AWS)". Never more
than three mentions, never a bare keyword list, never a term the record does not support.
SOUND HUMAN: never spearheaded, leveraged, drove, orchestrated, passionate, proven track
record, cutting-edge, seamless, robust, dynamic, synergy, results-driven, "a testament
to", "fast-paced". Vary sentence shape; prefer the candidate's own wording from the record.
FACTS: every number must come from the record; never add an employer, date, team size or
figure; never upgrade a contract into employment; never name a technology, model or vendor
the record does not name; never assert years "on" a subject unless the record states that
span. NEVER use the em dash character.
"""

LETTER_PART = (
    "\n\nTHEN, in the same answer, write the cover letter for this ad under the rules "
    "below, for the CV you have just written. Never mention anything that CV does not "
    "carry.\n\n" + LETTER_SYSTEM.replace("Return ONLY the letter text.", "").strip())

RETURN = (
    '\n\nReturn ONLY JSON: {"headline": str, "summary": [str], "skills": [{"label": str, '
    '"text": str}], "live_projects": bool, "roles": [{"scope": str|null, "bullets": '
    '[{"text": str, "source": str, "priority": 1|2|3}]}], "letter": str}')

COMPOSE_SYSTEM = SYSTEM + LETTER_PART + RETURN

REVISE_SYSTEM = (
    SYSTEM + "\n\nYou are REVISING a draft you wrote earlier. Reviewers found blocking "
    "problems, listed below. Fix exactly those and change nothing else: keep every other "
    "line as it is, word for word. Return the complete draft, revised. The LETTER is part "
    "of the draft: return it word for word as it is, unless one of the problems is about "
    "the letter, and then change only the sentences that problem is about."
    + LETTER_PART + RETURN)


def _norm(s: str) -> str:
    s = s.replace("**", "").replace("`", "").lower()
    s = re.sub(r"[‘’]", "'", s)
    s = re.sub(r"[“”]", '"', s)
    s = re.sub(r"[–—-]", "-", s)
    return re.sub(r"\s+", " ", s).strip()


_NUM = re.compile(r"\d+(?:[.,]\d+)*")


def _numbers(s: str) -> set[str]:
    return {n.replace(",", "") for n in _NUM.findall(s)}


class Sources:
    """Everything a claim may rest on: the record, the user's notes, the template text."""

    def __init__(self, record: str, evidence: list[str] | None, master_text: str):
        raw = "\n".join([record, *(evidence or []), master_text])
        self.text = _norm(raw)
        self.numbers = _numbers(raw)

    def has_quote(self, quote: str) -> bool:
        q = _norm(quote).strip(" .\"'")
        return len(q) >= 12 and q in self.text

    def unknown_numbers(self, text: str) -> set[str]:
        return {n for n in _numbers(text) if n not in self.numbers}


def _page_problem(text: str, sources: Sources) -> str | None:
    """Why `text` may not go on the page, or None when it may."""
    if not text or not text.strip():
        return "empty"
    leaked = banned_on_page().search(text)
    if leaked:
        return f"annotation or banned phrase {leaked.group(0)!r}"
    tell = LLM_TELLS.search(text)
    if tell:
        return f"machine-sounding word {tell.group(0)!r}"
    unknown = sources.unknown_numbers(text)
    if unknown:
        return f"number(s) not in the record: {', '.join(sorted(unknown))}"
    return None


def _clean(text) -> str:
    text = str(text or "").strip()
    # The em dash is replaced rather than rejected: the sentence is still good.
    return re.sub(r"\s*—\s*", ", ", text)


def validate(data: dict, t: Template, sources: Sources) -> tuple[CVContent, list[str]]:
    """Turn the model's JSON into content that is safe to print. Anything that fails a
    check is dropped or replaced by the master's own wording, and reported."""
    fallback = master_content(t)
    report: list[str] = []
    data = data if isinstance(data, dict) else {}

    headline = _clean(data.get("headline"))
    # Never wider than the master's own headline, which is known to sit on one line.
    # The width check alone passed a headline that wrapped in the real render.
    limit = _width(fallback.headline, HEADLINE_PT, ARIAL_BOLD)
    if not headline or _page_problem(headline, sources) or "  ·  " not in headline \
            or _width(headline, HEADLINE_PT, ARIAL_BOLD) > limit:
        if headline:
            report.append(f"headline kept from the master: {headline[:60]!r} did not pass")
        headline = fallback.headline

    summary = [_clean(s) for s in (data.get("summary") or []) if _clean(s)][:MAX_SUMMARY_PARAS]
    bad = [p for s in summary if (p := _page_problem(s, sources))]
    if not summary or bad:
        report.append("summary kept from the master" + (f": {bad[0]}" if bad else ""))
        summary = fallback.summary

    skills = []
    for s in (data.get("skills") or [])[:MAX_SKILLS]:
        if not isinstance(s, dict):
            continue
        label, text = _clean(s.get("label")).rstrip(":").strip(), _clean(s.get("text"))
        if label.lower().startswith("languages"):
            continue
        problem = _page_problem(f"{label} {text}", sources) if label and text else "empty"
        if not problem and (len(label.split()) > 4 or len(text) > MAX_SKILL_CHARS):
            problem = "too long for a skills line"
        if problem:
            report.append(f"skills line {label[:30]!r} dropped: {problem}")
            continue
        skills.append((label, text))
    if len(skills) < 3:
        report.append("skills kept from the master: too few usable lines")
        skills = fallback.skills

    roles_in = data.get("roles") or []
    roles: list[RoleContent] = []
    for i, slot in enumerate(t.roles):
        rd = roles_in[i] if i < len(roles_in) and isinstance(roles_in[i], dict) else None
        if rd is None:
            report.append(f"{slot.label}: missing from the draft, master wording used")
            roles.append(fallback.roles[i])
            continue
        scope = _clean(rd.get("scope")) or None
        if scope and _page_problem(scope, sources):
            report.append(f"{slot.company}: scope line kept from the master: "
                          f"{_page_problem(scope, sources)}")
            scope = slot.scope
        bullets = []
        for b in (rd.get("bullets") or [])[:MAX_BULLETS_PER_ROLE]:
            if not isinstance(b, dict):
                continue
            text, source = _clean(b.get("text")), str(b.get("source") or "")
            problem = _page_problem(text, sources)
            # A bullet that is itself word for word in the sources (the record, the master
            # or, when revising, the draft being revised) needs no separate source: a
            # revision mis-copied one and an approved bullet was dropped for it.
            if not problem and not (sources.has_quote(source) or sources.has_quote(text)):
                problem = f"source not found in the record: {source[:60]!r}"
            if problem:
                report.append(f"{slot.company}: dropped {text[:60]!r}: {problem}")
                continue
            try:
                prio = min(3, max(1, int(b.get("priority", 2))))
            except (TypeError, ValueError):
                prio = 2
            bullets.append(Bullet(text, source, prio))
        if not bullets:
            report.append(f"{slot.company}: no usable bullet, master wording used")
            bullets = fallback.roles[i].bullets
        roles.append(RoleContent(scope, bullets))

    return CVContent(headline=headline, summary=summary, skills=skills, roles=roles,
                     live_projects=bool(data.get("live_projects"))
                     and t.live_projects_xml is not None), report


def _prompt(analysis: JobAnalysis, t: Template, master_text: str,
            evidence: list[str] | None, ad_text: str = "") -> str:
    roles = "\n".join(f"{i}. {r.label}" for i, r in enumerate(t.roles))
    # Stable parts first (record, rules, template), the job last: cacheable prefix.
    prompt = (career_block().lstrip() + rules_block()
              + f"\n\nThe template CV, for reference (its wording is approved and may be "
                f"reused):\n{master_text}"
              + f"\n\nFixed role list, in this order:\n{roles}")
    if evidence:
        prompt += evidence_block(evidence)
    sign = signoff_name()
    if sign:
        prompt += f'\n\nSign the cover letter as "{sign}". Never any other name.'
    prompt += f"\n\nJob analysis:\n{json.dumps(analysis.to_dict(), indent=1)}"
    if ad_text.strip():
        prompt += f"\n\nThe job ad as posted (for the letter):\n{ad_text.strip()[:AD_CHARS]}"
    return prompt


async def compose(analysis: JobAnalysis, t: Template, master_text: str,
                  evidence: list[str] | None = None, previous: dict | None = None,
                  blocking: list[str] | None = None, ad_text: str = "",
                  model: str | None = None, extra_source: str = "") -> tuple[CVContent, str, list[str], dict]:
    """One draft of (content, letter, report, raw JSON). With `previous` and `blocking`
    it revises that draft instead of starting again, so a fix in round two cannot
    quietly undo what round one got right."""
    prompt = _prompt(analysis, t, master_text, evidence, ad_text)
    if previous is not None:
        system = REVISE_SYSTEM
        prompt += ("\n\nYOUR PREVIOUS DRAFT:\n" + json.dumps(previous, ensure_ascii=False, indent=1)
                   + "\n\nBLOCKING PROBLEMS TO FIX:\n" + "\n".join(f"- {n}" for n in blocking or []))
    else:
        system = COMPOSE_SYSTEM
    data = await ask_json(system, prompt, timeout=LONG_TIMEOUT, model=model)
    if not isinstance(data, dict):
        data = {}
    # extra_source: a draft already approved (a revision may keep its wording).
    sources = Sources(load_career(), evidence, master_text + "\n" + extra_source)
    content, report = validate(data, t, sources)
    # The name under the letter is set here, before any reviewer reads it: a model has
    # signed letters with names it made up.
    letter = fix_signoff(_clean(data.get("letter")))
    return content, letter, report, data
