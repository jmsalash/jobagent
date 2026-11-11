"""Turn recurring critic notes into master-CV advice.

A note that says "the top third reads wrong for these ads" cannot be fixed by tailoring
one pack, and until it is aggregated it is regenerated and discarded forever. Anything
seen in two or more separate applications is a pattern worth showing the user.
"""

MASTER_HINTS = (
    ("top third", "The top third of the CV reads wrong for these ads"),
    ("vocabulary", "Vocabulary these ads expect is missing from the CV"),
    ("buried", "Relevant evidence is buried too low"),
    ("absent from the cv", "Something these ads ask for is absent from the CV"),
    ("missing from the cv", "Something these ads ask for is missing from the CV"),
    # "master cv" is deliberately LAST: it is a generic catch-all and every other
    # pattern above is more specific. A note naming a specific gap ("Transformer
    # vocabulary is missing; this needs a change to the master CV") must file under
    # its specific label, not the generic one, and only a note that matches nothing
    # more specific falls through to here.
    ("master cv", "Needs a change to the master CV"),
)

# Substrings that mean a note mentioning "master cv" is saying the OPPOSITE of what
# MASTER_HINTS' "master cv" pattern assumes: that no master CV change is needed at all
# ("fixable by tailoring, no master CV change needed"). The recruiter prompt now
# requires every note to say whether it is fixable by tailoring or needs a master CV
# change, so a plain substring match on "master cv" alone would misfile these.
_MASTER_CV_NEGATIONS = ("no master cv", "not a master cv", "does not need")

MIN_APPLICATIONS = 2


def pattern_key(label: str, applications) -> str:
    """Identifies one pattern as seen on one set of jobs. A fix approved or dismissed for
    it stays hidden until the same complaint turns up on a new job, which means the fix
    did not work and it is worth showing again."""
    return label + "|" + ",".join(str(a) for a in sorted(a for a in applications if a is not None))
MAX_EXAMPLES = 3


def _select_examples(notes: list[tuple]) -> list[str]:
    """Prefer one example per distinct application before repeating an application:
    a pattern advertised as recurring across packs should not show three examples
    that all came from the same pack."""
    seen_apps: set = set()
    first_pass: list[str] = []
    leftover: list[str] = []
    for app_id, note in notes:
        if app_id not in seen_apps:
            seen_apps.add(app_id)
            first_pass.append(note)
        else:
            leftover.append(note)
    examples = first_pass[:MAX_EXAMPLES]
    if len(examples) < MAX_EXAMPLES:
        examples += leftover[:MAX_EXAMPLES - len(examples)]
    return examples


def cluster_notes(rows: list[dict]) -> list[dict]:
    buckets: dict[str, dict] = {}
    for row in rows:
        note = str(row.get("note", ""))
        low = note.lower()
        if "overreach:" in low:
            # An authenticity-critic overreach note is a per-pack claim problem, not
            # a recurring master-CV pattern, even when its quoted text happens to
            # contain a word ("vocabulary", "buried", ...) that a MASTER_HINTS
            # pattern matches on. Exclude it from clustering entirely.
            continue
        if row.get("passed") is True or "does not support" in low:
            # A PASS note on a weak-fit pack (the recruiter now emits notes even when
            # it passes) is not a recurring pattern to act on: e.g. "the ad's
            # vocabulary is absent, but their experience does not support it" would
            # otherwise surface as "Vocabulary these ads expect is missing from the
            # CV", and following that would put an unsupported claim on the CV. Skip
            # any note from a passed critique outright; also skip, regardless of the
            # passed flag, any note containing "does not support" as a second guard.
            continue
        for pattern, label in MASTER_HINTS:
            if pattern in low:
                if pattern == "master cv" and any(neg in low for neg in _MASTER_CV_NEGATIONS):
                    # "fixable by tailoring, no master CV change needed" mentions
                    # "master cv" but says the opposite of what this label means.
                    continue
                b = buckets.setdefault(label, {"label": label, "applications": [], "notes": [],
                                               "jobs": {}})
                app_id = row.get("application_id")
                if app_id not in b["applications"]:
                    b["applications"].append(app_id)
                b["notes"].append((app_id, note))
                # Which job each note was about: a pattern is only believable, and only
                # checkable, when they can see the ads it came from.
                job = b["jobs"].setdefault(app_id, {"id": app_id, "title": row.get("title") or "",
                                                    "company": row.get("company") or "", "notes": []})
                job["notes"].append(note)
                break
    out = [{"label": b["label"], "count": len(b["applications"]),
            "applications": sorted(b["applications"]), "examples": _select_examples(b["notes"]),
            "jobs": sorted(b["jobs"].values(), key=lambda j: j["id"] or 0, reverse=True),
            "key": pattern_key(b["label"], b["applications"])}
           for b in buckets.values() if len(b["applications"]) >= MIN_APPLICATIONS]
    return sorted(out, key=lambda b: b["count"], reverse=True)


# ---- A proposed fix, short enough to approve at a glance -----------------------------

import json  # noqa: E402

from jobagent import paths  # noqa: E402
from jobagent.core.career import load_career  # noqa: E402
from jobagent.core.llm import FAST, ask_json  # noqa: E402
from jobagent.core.rules import load_rules  # noqa: E402

FIX_SYSTEM = """Reviewers made the same complaint about several of the candidate's tailored
CVs. Propose ONE fix the candidate can approve at a glance. Two kinds are possible:
- "rule": a writing rule added to the instructions every future CV is written with, e.g.
  "For AI leadership roles, open the summary with the applied AI work, not the BI years."
- "record": a fact missing from the career record that the reviewers' point shows is
  worth stating, ONLY if the record or the notes already show it is true. Phrase it as
  the fact itself.
If the complaint is a real gap in experience that no wording can honestly fix, say so:
kind "none". Never propose claiming experience the record does not support.
The candidate's writing rules win: never propose a fix that breaks one of them. If the
only fix the reviewers want would break a rule, use kind "none" and name the rule.
Return ONLY JSON: {"kind": "rule"|"record"|"none", "fix": "<one sentence, max 30 words>",
"why": "<one short sentence naming the jobs' common ground, max 20 words>"}"""


def _store_path():
    return paths.data_dir() / "insight-fixes.json"


def load_store() -> dict:
    try:
        return json.loads(_store_path().read_text(encoding="utf8"))
    except (OSError, ValueError):
        return {}


def save_store(store: dict) -> None:
    _store_path().write_text(json.dumps(store, indent=2, ensure_ascii=False), encoding="utf8")


async def propose_fix(pattern: dict) -> dict:
    store = load_store()
    entry = store.get(pattern["key"]) or {}
    if entry.get("proposal"):
        return entry["proposal"]
    jobs = "\n".join(
        f"- {j['title']} at {j['company']}: " + " / ".join(n[:400] for n in j["notes"][:2])
        for j in pattern["jobs"][:6])
    prompt = (f"The complaint: {pattern['label']}\n\nWhat the reviewers said, per job:\n{jobs}"
              f"\n\nThe candidate's writing rules:\n{load_rules()[:3000]}"
              f"\n\nThe career record:\n{load_career()}")
    data = await ask_json(FIX_SYSTEM, prompt, model=FAST)
    if not isinstance(data, dict):
        data = {}
    kind = data.get("kind") if data.get("kind") in ("rule", "record", "none") else "none"
    proposal = {"kind": kind, "fix": str(data.get("fix") or "").strip(),
                "why": str(data.get("why") or "").strip()}
    store = load_store()
    store.setdefault(pattern["key"], {})["proposal"] = proposal
    save_store(store)
    return proposal


def mark(key: str, outcome: str, fix: str = "") -> None:
    store = load_store()
    store.setdefault(key, {}).update(outcome=outcome, fix=fix)
    save_store(store)


def open_patterns(patterns: list[dict]) -> list[dict]:
    """The patterns not yet approved or dismissed, each with its proposal if one exists."""
    store = load_store()
    out = []
    for p in patterns:
        entry = store.get(p["key"]) or {}
        if entry.get("outcome"):
            continue
        out.append(p | {"proposal": entry.get("proposal")})
    return out


def add_rule(rule: str) -> None:
    """Add a rule to the user's writing rules, above the "Never write" list, under a
    heading that says where it came from."""
    from jobagent.core.rules import ensure_rules_file
    from jobagent.paths import rules_path
    ensure_rules_file()
    p = rules_path()
    text = p.read_text(encoding="utf8")
    line = f"- {rule.strip()}\n"
    head = "## From reviewer notes\n\n"
    if head in text:
        i = text.index(head) + len(head)
        text = text[:i] + line + text[i:]
    elif "## Never write" in text:
        i = text.index("## Never write")
        text = text[:i] + head + line + "\n" + text[i:]
    else:
        text = text.rstrip() + "\n\n" + head + line
    p.write_text(text, encoding="utf8")
