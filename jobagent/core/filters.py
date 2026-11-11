import json

from jobagent.core.analyze import JobAnalysis
from jobagent.cv.masters import EU_EEA, UK_NAMES
from jobagent.ingest.base import RawJob

ISO2 = {"gb", "uk", "es", "de", "fr", "it", "nl", "be", "ie", "pt", "at", "pl", "se",
        "dk", "fi", "no", "ch", "gr", "cz", "ro", "hu", "lu", "ee", "lv", "lt", "sk",
        "si", "hr", "bg", "cy", "mt", "is"}
ELIGIBLE_COUNTRIES = UK_NAMES | EU_EEA | ISO2


def _eligible(country: str | None) -> bool | None:
    if not country:
        return None  # unknown
    return country.strip().lower() in ELIGIBLE_COUNTRIES


def pre_filter(job: RawJob, profile: dict) -> str | None:
    if profile.get("salary_disclosed_only") and not job.salary_disclosed:
        return "salary not disclosed"
    # Salary is deliberately NOT a filter. Cutting on an advertised number discarded 276
    # jobs in one run while letting through every ad that named no number at all, so it
    # punished transparency rather than low pay. It is a ranking penalty now: see
    # core/rank.py, which pushes an underpaying ad down instead of hiding it.
    allowed = set(json.loads(profile.get("employment_types_json") or "[]"))
    if allowed and job.employment_hint not in ("unclear", "either") and job.employment_hint not in allowed:
        return "employment type excluded"
    if profile.get("remote_only") and job.remote_hint == "onsite":
        return "onsite role, remote-only profile"
    if job.remote_hint in ("hybrid", "onsite") and _eligible(job.country) is False:
        return "location ineligible (hybrid/onsite outside UK/Europe)"
    return None


def post_filter(analysis: JobAnalysis, profile: dict) -> str | None:
    if profile.get("remote_only") and analysis.remote_policy in ("hybrid", "onsite"):
        return "not fully remote (per description)"
    if analysis.remote_policy in ("hybrid", "onsite") and _eligible(analysis.country) is False:
        return "location ineligible (per description)"
    if profile.get("salary_disclosed_only") and not analysis.salary_disclosed:
        return "salary not disclosed (per description)"
    return None
