import json
from dataclasses import asdict, dataclass, field

from jobagent.core.analyze import JobAnalysis
from jobagent.core.evidence import evidence_block
from jobagent.core.career import career_block
from jobagent.core.llm import ask_json

RECOMMENDATIONS = {"apply", "borderline", "skip"}

# The rubric, in one place. The prompt text below is generated from it, the API serves it
# to the UI, and the UI labels every bar with its maximum. They read "must haves +29" as a
# strong result when it is 29 out of 45, because nothing on the page said out of what.
COMPONENTS = [
    {"key": "must_haves", "label": "Must haves", "min": 0, "max": 45,
     "hint": "how well their experience covers the ad's must-haves, WEIGHTED by how central "
             "each one is to actually doing the job. Ads pad this list: a genuine core "
             "requirement and a line of boilerplate are not worth the same, so decide "
             "which few requirements the role really turns on and score mostly on those. "
             "Missing a peripheral tool named once should cost very little; missing the "
             "thing the job exists to do should cost most of the component"},
    {"key": "nice_to_haves", "label": "Nice to haves", "min": 0, "max": 12,
     "hint": "the same for the ad's nice-to-haves"},
    {"key": "seniority", "label": "Seniority", "min": 0, "max": 22,
     "hint": "penalize both under- and over-qualification"},
    {"key": "sector_affinity", "label": "Sector affinity", "min": 0, "max": 21,
     "hint": "how close the ad's sector and domain are to the sectors and domains the "
             "career record shows real depth in"},
    {"key": "location_friction", "label": "Location friction", "min": -15, "max": 0,
     "hint": "0 when the location and work model fit what the career record says about "
             "where the candidate lives, their right to work and the work they are open to; "
             "negative for heavy commuting, relocation they have not offered, or awkward "
             "geography"},
    {"key": "red_flags", "label": "Red flags", "min": -30, "max": 0,
     "hint": "mandatory languages not held, clearance, visa walls"},
]

POSITIVE_KEYS = [c["key"] for c in COMPONENTS if c["min"] == 0 and c["max"] > 0]


def _rubric_lines() -> str:
    out = []
    for c in COMPONENTS:
        span = f"{c['min']} to {c['max']}" if c["min"] < 0 else f"0-{c['max']}"
        out.append(f"- {c['key']} ({span}): {c['hint']}.")
    return "\n".join(out)


SYSTEM = f"""You score job fit for this candidate using a strict rubric. Score ONLY from
what the candidate's CV, canonical facts and full career record support; do not invent
experience. Score the CANDIDATE, not the page: the master CV shown is trimmed to two
pages for one role family, so when their full career record evidences a must-have that the
master omits, it still counts. Say so, because it also tells them the tailored CV needs to
surface that experience.
Rubric components: the four positive components ({", ".join(POSITIVE_KEYS)}) sum to a
0-100 base score; location_friction and red_flags then subtract from that base, so a
perfect job with no friction and no red flags can reach 100.
{_rubric_lines()}
recommendation: apply (>=70), borderline (50-69), skip (<50).

Then score the same ad a SECOND time, as "screening_score" (0-100), answering a different
question: what would an automated screener or a recruiter working through the stated
criteria give them? That reading is literal and unforgiving. It matches stated years,
named tools, named titles and named qualifications against what the CV says, gives no
credit for adjacent or transferable experience, and treats an unmet stated requirement as
a fail rather than as a gap to weigh. Say in "screening_rationale" (1 to 3 sentences)
which stated criteria a literal reading would mark them down on, and which words the CV
would need to carry to pass it.
The two numbers answer different questions and are expected to differ: the rubric score
says whether they could do the job, the screening score says whether they would survive the
filter in front of it. Do not move either one towards the other.

For EVERY component, explain the number in two separate fields:
- "credit": what earned the points it got. One or two sentences, naming the specific
  experience. For the two negative components, "credit" says what is fine about it.
- "gap": what stopped it scoring higher, and what would change it. One or two sentences,
  naming the specific thing that is missing or in the way. Write "" only when the
  component genuinely scored its maximum.
Be concrete and name things: an ad, a role, a tool, a year. Never write a component note
that would be true of any job.
NEVER use the em dash character anywhere in your output.

Return ONLY JSON: {{"score": int, "screening_score": int, "screening_rationale": str,
"recommendation": str, "rationale": str (2-3 sentences,
the overall verdict only, since the detail lives in the component notes), "components":
{{{", ".join(f'"{c["key"]}": int' for c in COMPONENTS)}}}, "component_notes":
{{"<component key>": {{"credit": str, "gap": str}}, ...one entry per component}}}}"""

@dataclass
class FitScore:
    score: int = 0
    recommendation: str = "borderline"
    rationale: str = ""
    components: dict = field(default_factory=dict)
    # What a literal screener would give them, as opposed to what they are actually worth for
    # the job. Ads pad their must-have lists, so the rubric score weights requirements by
    # how central they are; this one deliberately does not, and the gap between the two
    # is the practical question of whether their CV carries the words the filter looks for.
    screening_score: int | None = None
    screening_rationale: str = ""
    # Per component: what earned the points, and what stopped it scoring higher. The
    # single rationale paragraph could not answer "why 29 and not 40 on must haves",
    # which is the only question worth asking of a score.
    component_notes: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "FitScore":
        score = max(0, min(100, int(d.get("score", 0))))
        rec = d.get("recommendation", "borderline")
        raw_notes = d.get("component_notes") or {}
        notes = {}
        if isinstance(raw_notes, dict):
            for c in COMPONENTS:
                n = raw_notes.get(c["key"])
                if isinstance(n, dict):
                    entry = {"credit": str(n.get("credit", "")).strip(),
                             "gap": str(n.get("gap", "")).strip()}
                elif n:
                    # A model that answered with one string still said something useful;
                    # keep it rather than dropping the explanation on the floor.
                    entry = {"credit": str(n).strip(), "gap": ""}
                else:
                    continue
                if entry["credit"] or entry["gap"]:
                    notes[c["key"]] = entry
        raw_screen = d.get("screening_score")
        try:
            screening = max(0, min(100, int(raw_screen))) if raw_screen is not None else None
        except (TypeError, ValueError):
            screening = None
        return cls(
            score=score,
            recommendation=rec if rec in RECOMMENDATIONS else "borderline",
            rationale=str(d.get("rationale", "")),
            components=dict(d.get("components", {})),
            screening_score=screening,
            screening_rationale=str(d.get("screening_rationale", "")),
            component_notes=notes,
        )


async def score_fit(analysis: JobAnalysis, master_text: str,
                    preferences: list[str] | None = None,
                    evidence: list[str] | None = None, model: str | None = None) -> FitScore:
    # Stable parts first (record, rules, template), what changes per job last, so the
    # long shared prefix can be served from the prompt cache.
    prompt = (career_block().lstrip()
              + f"\n\nCV (chosen master, plain text):\n{master_text}"
              + f"\n\nJob analysis:\n{json.dumps(analysis.to_dict(), indent=1)}")
    if preferences:
        bullets = "\n".join(f"- {p}" for p in preferences[-20:])
        prompt += ("\n\nCandidate's own past rejections (learn their taste; downrank jobs "
                   f"resembling these):\n{bullets}")
    if evidence:
        prompt += evidence_block(evidence)
    data = await ask_json(SYSTEM, prompt, model=model)
    return FitScore.from_dict(data if isinstance(data, dict) else {})
