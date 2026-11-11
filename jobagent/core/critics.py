import json
from dataclasses import asdict, dataclass, field

from jobagent.core.analyze import JobAnalysis
from jobagent.core.evidence import evidence_block
from jobagent.core.career import career_block
from jobagent.core.llm import LONG_TIMEOUT, REVIEW, ask_json
from jobagent.core.rules import rules_block

RECRUITER_SYSTEM = """You are a sceptical recruiter reviewing an application PACK for the
ad below. Judge the pack, not the candidate's chances.

The question is: given this candidate's real history and this ad, is this the strongest
HONEST presentation of them? Look at: (1) does the CV surface the evidence this ad actually
asks about, and is anything relevant buried or missing? (2) does the top third read right
for this ad, or is prime space spent on weakly relevant material? (3) is the vocabulary the
ad's own, where the candidate's experience genuinely supports it? (4) is the cover letter specific to
this company and role rather than template-shaped? (5) are the CV and letter consistent
with each other?

You are given the candidate's full career record alongside the pack. It is longer than any CV and it
is the yardstick for "missing": when it evidences something this ad asks about and the
tailored CV does not show it, that is a real gap, and your note should name the role and
the work it comes from so it can be surfaced.

Give EVERY note a severity, and be strict about which:

- "blocking": the pack cannot be sent as it stands. The CV and the letter contradict each
  other or the ad. A stated must-have the candidate clearly meets is evidenced NOWHERE in the pack.
  The letter is generic enough to be for another company. A claim is made that the career
  record does not support. Something in the pack is simply wrong.
- "improvement": everything else. Better positioning, more of the ad's vocabulary, a
  buried line worth promoting, prime space that could be spent better, a stronger opening.

Most packs have no blocking notes and many improvements. That is the expected outcome and
you should return it without hesitation. A CV is two pages against a career record many
times longer, so something relevant is ALWAYS left out and some ad phrase is ALWAYS
unmirrored: those are improvements, not defects, and calling them blocking would mean no
pack ever ships. Reserve blocking for what would embarrass the candidate if a recruiter read it.

A weak fit is NOT a reason to block. If the candidate is a poor match for this ad, say so
plainly in one note and block nothing: deciding whether to apply is their call.

Keep it short: at most eight notes, each at most three sentences, most important first.

Every note must be actionable. Say what to change, and say whether it can be fixed by
tailoring this pack or whether it needs a change to the master CV itself.

NEVER use the em dash character in a note.

Return ONLY JSON: {"notes": [{"text": str, "severity": "blocking"|"improvement"}, ...]}"""

AUTHENTICITY_SYSTEM = """You check a tailored CV and cover letter for claims the
candidate's career record does not support. You are given the template CV, the tailored CV,
the letter and the full career record. Something absent from the template but present in
the record is SUPPORTED: the template is a two-page selection, the record is the truth.

Report ONLY the claims that are not plainly supported, each classified:
- "stretch": justifiable from the record, but pushing it.
- "overreach": not supported by the record. Quote the exact offending text.
Check the headline too: a title the record does not evidence is an overreach. Check the
letter's claims as well. Count the claims you checked and found supported, but do not
list them. NEVER use the em dash character in a reason or note.
Return ONLY JSON:
{"supported_count": int, "deviations": [{"text": str, "classification": "stretch|overreach",
"reason": str}], "notes": [str, ...]}"""


@dataclass
class Critique:
    critic: str
    passed: bool
    notes: list[str] = field(default_factory=list)
    deviations: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


async def recruiter_critique(analysis: JobAnalysis, cv_text: str, letter: str,
                             evidence: list[str] | None = None) -> Critique:
    # Stable parts first (record, rules, template), what changes per job last, so the
    # long shared prefix can be served from the prompt cache.
    prompt = career_block().lstrip() + rules_block()
    if evidence:
        prompt += evidence_block(evidence)
    prompt += (f"\n\nJob analysis:\n{json.dumps(analysis.to_dict(), indent=1)}\n\n"
               f"Tailored CV text:\n{cv_text}\n\nCover letter:\n{letter}")
    data = await ask_json(RECRUITER_SYSTEM, prompt, timeout=LONG_TIMEOUT, model=REVIEW)
    if not isinstance(data, dict):
        data = {}

    # The verdict is computed here, not asked for, the same way the authenticity critic
    # works. Asked for, it failed five packs out of five: the old prompt said to fail when
    # relevant evidence was missing or the ad's vocabulary absent, and both are always true
    # to some degree, so the pass condition could never be met and every pack burned three
    # rounds for nothing.
    blocking, notes = [], []
    legacy = []
    for n in data.get("notes", []):
        if isinstance(n, dict):
            text = str(n.get("text", "")).strip()
            if not text:
                continue
            if str(n.get("severity", "")).strip().lower() == "blocking":
                blocking.append(text)
                notes.append(f"blocking: {text}")
            else:
                notes.append(text)
        elif n:
            legacy.append(str(n))

    if legacy and not notes:
        # A model that answered in the old shape said something useful; keep it, and fall
        # back to whatever verdict it gave rather than passing a pack on a technicality.
        return Critique(critic="recruiter", passed=bool(data.get("passed", False)),
                        notes=legacy)

    return Critique(critic="recruiter", passed=not blocking, notes=notes + legacy)


async def authenticity_critique(master_text: str, tailored_text: str, letter: str,
                                evidence: list[str] | None = None) -> Critique:
    # Stable parts first (record, rules, template), what changes per job last, so the
    # long shared prefix can be served from the prompt cache.
    prompt = career_block().lstrip() + rules_block() + f"\n\nTemplate CV text:\n{master_text}"
    if evidence:
        prompt += evidence_block(evidence)
    prompt += f"\n\nTailored CV text:\n{tailored_text}\n\nCover letter:\n{letter}"
    data = await ask_json(AUTHENTICITY_SYSTEM, prompt, timeout=LONG_TIMEOUT, model=REVIEW)
    if not isinstance(data, dict):
        data = {}
    deviations = [d for d in data.get("deviations", []) if isinstance(d, dict)]
    notes = [str(n) for n in data.get("notes", [])]

    def _classification(d: dict) -> str:
        cls = str(d.get("classification", "")).strip().lower()
        # fail-closed: an unclassifiable/unexpected value must not pass the pack
        return cls if cls in ("supported", "stretch", "overreach") else "overreach"

    counts = {"supported": 0, "stretch": 0, "overreach": 0}
    for d in deviations:
        counts[_classification(d)] += 1
    try:
        counts["supported"] += max(0, int(data.get("supported_count", 0)))
    except (TypeError, ValueError):
        pass
    passed = True
    if counts["overreach"] > 0:
        passed = False
        for d in deviations:
            if _classification(d) == "overreach":
                notes.append(f"overreach: {d.get('text', '')!r}: {d.get('reason', '')}")
    if counts["stretch"] > counts["supported"]:
        passed = False
        notes.append(
            f"too much stretch: {counts['stretch']} stretches vs {counts['supported']} supported changes"
        )
    return Critique(critic="authenticity", passed=passed, notes=notes, deviations=deviations)
