"""The phrase bank: approved wording, written once, picked from per job.

Writing a CV from the whole career record is the expensive step (the strongest model,
thousands of reasoning tokens) and the step where a model can invent. The bank moves that
work to one moment: when the record changes, the strongest model writes every phrase a CV
could need (several headlines and summaries with different angles, skills lines, and many
bullets per role), each checked by code against the record exactly as a generated CV is.
After that, a CV for one job is a choice among approved phrases (jobagent/core/select.py),
which a small, fast model does well and cannot use to invent anything.

The bank lives in data/phrase-bank.json next to the record it was built from. A hash of
the record, the writing rules and the template says when it is out of date.
"""
import hashlib
import json
from datetime import datetime, timezone

from jobagent.core.career import career_block, load_career
from jobagent.core.compose import (HEADLINE_PT, MAX_SKILL_CHARS, Sources, _clean,
                                   _page_problem)
from jobagent.core.llm import LONG_TIMEOUT, ask_json
from jobagent.core.rules import load_rules, rules_block
from jobagent.cv.compose import Template, parse_template
from jobagent.cv.docx_edit import DocxPackage
from jobagent.cv.masters import template_path
from jobagent.cv.measure import ARIAL_BOLD, _width
from jobagent.paths import data_dir

SYSTEM = """You write the candidate's PHRASE BANK: every piece of approved wording their
CVs will later be assembled from. A smaller model will pick from it for each job ad, and
it can only use what you write here, so cover the whole record, from several angles.

You are given the fixed role list (title, employer, dates) and the career record. Write:
- headlines: 4 to 6, each two or three short titles in CAPITALS joined by "  ·  ", each
  with a one-word "angle" (e.g. leadership, consulting, data, research). Never longer than
  the template's headline. Only titles the roles evidence.
- summaries: 3 to 5, each one or two short paragraphs (70 to 100 words in total) leading
  with a different strength, each with an "angle". No "I" or "my".
- skills: 8 to 14 labelled lines, {"label", "text", "tags"}: a one-to-three-word label
  and a plain list of at most 150 characters, never a sentence. Different groupings, so a
  CV can show four or five that fit an ad.
- roles: one entry per role in the list, SAME ORDER, none skipped. Each has "scopes" (one
  or two plain one-line descriptions of what the company or team was) and "bullets": every
  achievement the record supports for that role, written as a CV bullet, up to 12 for a
  rich recent role and 2 to 4 for an old or thin one. Write short and long variants of the
  most important achievements. Each scope is {"text", "source"}, sourced like a bullet.
Never write about work model, location, availability, relocation, right to work or
sponsorship anywhere in the bank: those are not CV content.

Every bullet is {"text", "source", "tags"}:
- source: a phrase of at least six words copied EXACTLY, character for character, from the
  career record that the bullet is based on. Code checks it; a bullet whose source is not
  found is thrown away.
- tags: 2 to 5 lowercase themes a job ad might ask for (e.g. leadership, cloud, consulting,
  computer-vision, stakeholders, startup, research, data).

STYLE: one idea per bullet, at most two lines (about 200 characters), opening with a plain
past-tense verb; the scale or result at the end where the record has one; plain words over
jargon; no "I" or "my". SOUND HUMAN: never spearheaded, leveraged, drove, orchestrated,
passionate, proven track record, cutting-edge, seamless, robust, dynamic, synergy,
results-driven, "a testament to", "fast-paced"; vary sentence shape; prefer the candidate's
own wording. FACTS: every number must come from the record; never add an employer, date,
team size or figure; never upgrade a contract into employment; never name a technology,
model or vendor the record does not name. NEVER use the em dash character.

Return ONLY JSON: {"headlines": [{"text": str, "angle": str}], "summaries": [{"paragraphs":
[str], "angle": str}], "skills": [{"label": str, "text": str, "tags": [str]}], "roles":
[{"scopes": [{"text": str, "source": str}], "bullets": [{"text": str, "source": str,
"tags": [str]}]}]}"""


def bank_path():
    return data_dir() / "phrase-bank.json"


def _template() -> Template:
    return parse_template(template_path(None))


def fingerprint() -> str:
    """Changes whenever anything the bank was written from changes."""
    tmpl = template_path(None)
    parts = [load_career(), load_rules(),
             DocxPackage.load(tmpl).extract_text() if tmpl.exists() else ""]
    return hashlib.sha256("\n\x00".join(parts).encode("utf8")).hexdigest()[:16]


def load_bank() -> dict | None:
    try:
        return json.loads(bank_path().read_text(encoding="utf8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def status() -> str:
    stored = load_bank()
    if stored is None:
        return "missing"
    return "ready" if stored.get("fingerprint") == fingerprint() else "stale"


def _tags(raw) -> list[str]:
    return [str(t).strip().lower() for t in (raw or []) if str(t).strip()][:6]


def validate(data: dict, t: Template, sources: Sources) -> tuple[dict, list[str]]:
    """Keep only phrases that pass the same checks a generated CV does, and give each an
    id the selector can refer to."""
    report: list[str] = []
    data = data if isinstance(data, dict) else {}
    limit = _width(t.headline, HEADLINE_PT, ARIAL_BOLD)

    headlines = [{"id": "H0", "text": t.headline, "angle": "template"}]
    for h in data.get("headlines") or []:
        text = _clean(h.get("text") if isinstance(h, dict) else h)
        problem = _page_problem(text, sources) if text else "empty"
        if not problem and ("  ·  " not in text or _width(text, HEADLINE_PT, ARIAL_BOLD) > limit):
            problem = "not a one-line headline"
        if problem:
            report.append(f"headline dropped: {text[:50]!r}: {problem}")
            continue
        headlines.append({"id": f"H{len(headlines)}", "text": text,
                          "angle": str(h.get("angle", "")) if isinstance(h, dict) else ""})

    summaries = [{"id": "S0", "paragraphs": list(t.summary), "angle": "template"}]
    for s in data.get("summaries") or []:
        paras = [_clean(p) for p in (s.get("paragraphs") or []) if _clean(p)][:2] \
            if isinstance(s, dict) else []
        bad = [p for x in paras if (p := _page_problem(x, sources))]
        if not paras or bad:
            report.append(f"summary dropped: {bad[0] if bad else 'empty'}")
            continue
        summaries.append({"id": f"S{len(summaries)}", "paragraphs": paras,
                          "angle": str(s.get("angle", ""))})

    skills = [{"id": f"K{i}", "label": label, "text": text, "tags": []}
              for i, (label, text) in enumerate(t.skills)]
    for k in data.get("skills") or []:
        if not isinstance(k, dict):
            continue
        label, text = _clean(k.get("label")).rstrip(":").strip(), _clean(k.get("text"))
        problem = _page_problem(f"{label} {text}", sources) if label and text else "empty"
        if not problem and (label.lower().startswith("languages") or len(label.split()) > 4
                            or len(text) > MAX_SKILL_CHARS):
            problem = "not a short skills line"
        if problem:
            report.append(f"skills line dropped: {label[:30]!r}: {problem}")
            continue
        skills.append({"id": f"K{len(skills)}", "label": label, "text": text,
                       "tags": _tags(k.get("tags"))})

    roles_in = data.get("roles") or []
    roles = []
    for i, slot in enumerate(t.roles):
        rd = roles_in[i] if i < len(roles_in) and isinstance(roles_in[i], dict) else {}
        scopes = []
        if slot.scope:
            scopes.append({"id": f"R{i}C0", "text": slot.scope})
        for sc in rd.get("scopes") or []:
            # A scope line describes the company or team, which is exactly where a model
            # fills in plausible detail ("for career changers"), so it must be sourced too.
            text = _clean(sc.get("text") if isinstance(sc, dict) else sc)
            source = str(sc.get("source") or "") if isinstance(sc, dict) else ""
            problem = _page_problem(text, sources) if text else "empty"
            if not problem and not sources.has_quote(source):
                problem = "scope line without a source in the record"
            if problem:
                report.append(f"{slot.company}: scope dropped: {text[:50]!r}: {problem}")
                continue
            scopes.append({"id": f"R{i}C{len(scopes)}", "text": text})
        bullets = [{"id": f"R{i}B{j}", "text": b, "tags": ["template"]}
                   for j, b in enumerate(slot.bullets)]
        for b in rd.get("bullets") or []:
            if not isinstance(b, dict):
                continue
            text, source = _clean(b.get("text")), str(b.get("source") or "")
            problem = _page_problem(text, sources)
            if not problem and not sources.has_quote(source):
                problem = f"source not found in the record: {source[:50]!r}"
            if problem:
                report.append(f"{slot.company}: bullet dropped: {text[:50]!r}: {problem}")
                continue
            bullets.append({"id": f"R{i}B{len(bullets)}", "text": text,
                            "tags": _tags(b.get("tags"))})
        roles.append({"title": slot.title, "company": slot.company, "dates": slot.dates,
                      "scopes": scopes, "bullets": bullets})

    return {"headlines": headlines, "summaries": summaries, "skills": skills,
            "roles": roles}, report


async def build_bank(evidence: list[str] | None = None) -> dict:
    """Write, check and save the bank. Returns the stored document."""
    t = _template()
    master_text = DocxPackage.load(template_path(None)).extract_text()
    roles = "\n".join(f"{i}. {r.label}" for i, r in enumerate(t.roles))
    # Stable parts first, so the long record can be served from the prompt cache.
    prompt = (career_block() + rules_block()
              + f"\n\nThe template CV (its wording is approved and may be reused):\n{master_text}"
              + f"\n\nFixed role list, in this order:\n{roles}")
    if evidence:
        from jobagent.core.evidence import evidence_block
        prompt += evidence_block(evidence)
    data = await ask_json(SYSTEM, prompt, timeout=LONG_TIMEOUT * 2)
    bank, report = validate(data, t, Sources(load_career(), evidence, master_text))
    stored = {"built": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "fingerprint": fingerprint(), "bank": bank, "report": report}
    tmp = bank_path().with_suffix(".writing")
    tmp.write_text(json.dumps(stored, ensure_ascii=False, indent=1), encoding="utf8")
    tmp.replace(bank_path())
    return stored


def counts(bank: dict | None) -> dict:
    if not bank:
        return {"headlines": 0, "summaries": 0, "skills": 0, "bullets": 0}
    return {"headlines": len(bank["headlines"]), "summaries": len(bank["summaries"]),
            "skills": len(bank["skills"]),
            "bullets": sum(len(r["bullets"]) for r in bank["roles"])}
