from dataclasses import asdict, dataclass, field

from jobagent.core.llm import ask_json

REMOTE = {"remote", "hybrid", "onsite", "unclear"}
EMPLOYMENT = {"full_time", "contract", "either", "unclear"}

SYSTEM = """You analyze job ads for a candidate deciding whether and how to apply.
Extract facts stated in the ad; infer only what the text supports. Read the description
body for the TRUE remote policy and location requirements, not just any metadata line.
role_family: a short snake_case label for the kind of role, e.g. data_engineering,
product_management, ml_research, sales_engineering.
"company" and "title" are labels, not descriptions: they name the pack's files and head
its card. Give the employer's plain name and the role's plain name, nothing else. No
parentheses explaining that the poster is an agency, no location, no qualifiers. When an
agency posts on behalf of an unnamed client, "company" is the agency's own name; say
whatever needs saying about that arrangement in "red_flags".
Return ONLY JSON with exactly these keys:
title, company, seniority, sector, location, country, remote_policy
(remote|hybrid|onsite|unclear), employment_type (full_time|contract|either|unclear),
salary_disclosed (bool), salary_min (int|null), salary_max (int|null), salary_currency
(str|null), salary_is_estimate (bool, true only if you estimated an undisclosed salary),
must_haves (list of str), nice_to_haves (list of str), red_flags (list of str: mandatory
languages, clearance, strict on-site, visa restrictions), role_family, ad_vocabulary
(recurring phrases the ad itself uses for key concepts)."""


@dataclass
class JobAnalysis:
    title: str = ""
    company: str = ""
    seniority: str = ""
    sector: str = ""
    location: str = ""
    country: str | None = None
    remote_policy: str = "unclear"
    employment_type: str = "unclear"
    salary_disclosed: bool = False
    salary_min: int | None = None
    salary_max: int | None = None
    salary_currency: str | None = None
    salary_is_estimate: bool = False
    must_haves: list[str] = field(default_factory=list)
    nice_to_haves: list[str] = field(default_factory=list)
    red_flags: list[str] = field(default_factory=list)
    role_family: str = "general"
    ad_vocabulary: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "JobAnalysis":
        base = cls()
        kwargs = {k: d.get(k, getattr(base, k)) for k in base.__dataclass_fields__}
        if kwargs["remote_policy"] not in REMOTE:
            kwargs["remote_policy"] = "unclear"
        if kwargs["employment_type"] not in EMPLOYMENT:
            kwargs["employment_type"] = "unclear"
        if not str(kwargs.get("role_family") or "").strip():
            kwargs["role_family"] = "general"
        return cls(**kwargs)


async def analyze(ad_text: str, model: str | None = None) -> JobAnalysis:
    data = await ask_json(SYSTEM, f"Job ad:\n\n{ad_text[:20000]}", model=model)
    if not isinstance(data, dict):
        data = {}
    return JobAnalysis.from_dict(data)


BRIEF_SYSTEM = """The candidate has no job ad. They describe, in their own words, the kind
of role they want a CV for, e.g. "a consultancy role" or "an AI engineer job at a pharma
company working on cancer data". Turn that description into the profile of a typical ad
for such a role, so a CV can be tailored to it.
Use what the description says first. Fill the rest with what employers commonly ask for in
roles of that kind and seniority; never invent a specific employer. "company" is the
employer only if the description names one, otherwise an empty string. "title" is the
plain name of the role. Leave location, country, salary and remote policy unset unless the
description states them: the CV must not be tailored to a work model or a place.
role_family: a short snake_case label for the kind of role, e.g. consulting,
data_engineering, ml_engineering.
Return ONLY JSON with exactly these keys:
title, company, seniority, sector, location, country, remote_policy
(remote|hybrid|onsite|unclear), employment_type (full_time|contract|either|unclear),
salary_disclosed (false), salary_min (null), salary_max (null), salary_currency (null),
salary_is_estimate (false), must_haves (list of str), nice_to_haves (list of str),
red_flags (empty list), role_family, ad_vocabulary (phrases such ads typically use for the
key concepts)."""


def brief_as_ad(brief: str, analysis: JobAnalysis) -> str:
    """The text the CV and letter writers read in place of an ad: their own words first,
    then the profile drawn from them, labelled as such so nothing reads it as a real ad."""
    lines = [f"No job ad. The candidate asked for a CV for: {brief.strip()}", "",
             f"Typical role: {analysis.title}" + (f" ({analysis.seniority})" if analysis.seniority else "")]
    if analysis.sector:
        lines.append(f"Sector: {analysis.sector}")
    if analysis.must_haves:
        lines += ["What such roles usually ask for:"] + [f"- {m}" for m in analysis.must_haves]
    if analysis.nice_to_haves:
        lines += ["Often welcome:"] + [f"- {m}" for m in analysis.nice_to_haves]
    return "\n".join(lines)


async def analyze_brief(brief: str, model: str | None = None) -> JobAnalysis:
    data = await ask_json(BRIEF_SYSTEM, f"The candidate's description:\n\n{brief[:4000]}", model=model)
    if not isinstance(data, dict):
        data = {}
    analysis = JobAnalysis.from_dict(data)
    # Whatever the model guessed, a description carries no place, pay or work model.
    analysis.location, analysis.country, analysis.remote_policy = "", None, "unclear"
    analysis.salary_disclosed, analysis.salary_min, analysis.salary_max = False, None, None
    analysis.salary_currency, analysis.salary_is_estimate, analysis.red_flags = None, False, []
    if not analysis.title:
        analysis.title = brief.strip().splitlines()[0][:80]
    return analysis
