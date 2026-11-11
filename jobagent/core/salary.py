"""What a job pays: the ad's own figure when it gives one, otherwise an estimate.

The estimate is a suggestion shown under the salary box of each job, never filled in for
them: what they ask for is their decision. It is made once per job and kept.
"""
import json

from jobagent.core.analyze import JobAnalysis
from jobagent.core.llm import FAST, ask_json

SYSTEM = """Estimate the salary for a job, for a candidate deciding what to ask for.
Give the realistic gross annual base salary range for this role at this company in this
location, in the local currency, from what you know of the market (company size and
type, city, seniority, sector). If the role is a day-rate contract, give a day rate
instead. Round to sensible figures. Do not include bonus or equity in the range.
Return ONLY JSON: {"text": "<the range, e.g. 'EUR 95k-115k gross a year'>",
"basis": "<one short sentence on what it is based on, max 25 words>"}"""


def advertised(a: JobAnalysis) -> str:
    if not a.salary_disclosed or not (a.salary_min or a.salary_max):
        return ""
    cur = a.salary_currency or ""
    lo, hi = a.salary_min, a.salary_max
    fmt = lambda n: f"{n / 1000:.0f}k" if n and n >= 1000 else str(n)  # noqa: E731
    span = f"{fmt(lo)}-{fmt(hi)}" if lo and hi and lo != hi else fmt(lo or hi)
    return f"{cur} {span}".strip()


async def estimate(a: JobAnalysis, ad_text: str = "") -> dict:
    facts = {k: getattr(a, k) for k in ("title", "company", "seniority", "sector", "location",
                                        "country", "remote_policy", "employment_type")}
    prompt = f"The job:\n{json.dumps(facts, ensure_ascii=False)}"
    if ad_text:
        prompt += f"\n\nThe ad (for context):\n{ad_text[:3000]}"
    data = await ask_json(SYSTEM, prompt, model=FAST)
    if not isinstance(data, dict) or not str(data.get("text") or "").strip():
        return {}
    return {"text": str(data["text"]).strip()[:80], "basis": str(data.get("basis") or "").strip()[:200]}
