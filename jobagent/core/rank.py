"""A cheap, deterministic score for a job ad, computed without a model call.

The run can only afford to analyse a couple of dozen jobs a day, but a fetch brings in
hundreds. Something has to choose which ones get the expensive call. Until now nothing
did: the run took `survivors[:max_analyze]`, which is fetch order, so a perfect match
fetched three hundredth was never looked at and a Multi-Media Producer fetched first was.

This module is the ordering. It reads only the fields an adapter already returns, so it
costs nothing and can be applied to every job in the database, which also makes it the
sort key for browsing everything the run did not reach.

It is deliberately crude. It is not trying to be the fit score; it is trying to be much
better than arbitrary, and to be explainable in one line per signal so a surprising
position at the top or bottom of the list can be understood and argued with.
"""
import json
import re

# The scale is arbitrary but fixed: 0 is "nothing matched", 100 is "everything did".
# Weights are spread so that title evidence dominates, because on this data it is the one
# signal that is almost always present and almost always meaningful.
TITLE_HIT = 34          # the ad's title contains one of their search terms
TITLE_STRONG = 12       # ... and that term is the head of the title, not an aside
SENIORITY_MATCH = 14    # director / head / lead / principal / staff
SENIORITY_WRONG = -26   # junior / intern / graduate / apprentice
REMOTE_MATCH = 10
REMOTE_WRONG = -18
SALARY_ABOVE = 12
SALARY_BELOW_MAX = -20  # scaled by how far below, never a hard cut
SALARY_UNKNOWN = 0      # silence is not evidence either way
RECENCY_MAX = 8
AGENCY_HINT = -6

SENIOR_WORDS = ("director", "head of", "chief", "vp", "vice president", "principal",
                "staff", "lead", "manager", "founder", "cto", "architect")
JUNIOR_WORDS = ("junior", "intern", "internship", "graduate", "apprentice", "trainee",
                "placement", "entry level", "entry-level", "working student", "becario")
# Agencies repost the same role many times and rarely name the employer. Worth a nudge
# down, never an exclusion: European Tech Recruit is an agency and that ad scored well.
AGENCY_WORDS = ("recruit", "recruitment", "talent", "staffing", "consultancy services",
                "resourcing", "hays", "michael page", "robert walters")


# Adapters put whatever number the ad showed into salary_min/max without recording the
# period, so a 450 in that column is a day rate and a 17 is an hourly one. Treated as
# annual they read as "about 0% of the floor", which is both nonsense on the page and a
# salary filter that excludes every contract role, the one kind they explicitly wants to
# see. The thresholds are chosen so no plausible annual figure falls into them: nobody
# advertises a professional salary of 450 a year.
DAY_RATE_CEILING = 5000
HOUR_RATE_CEILING = 200
WORKING_DAYS = 220        # a contract year after holidays and gaps between engagements
WORKING_HOURS = 1800      # 37.5 hours over 48 weeks


def annualise(amount: float | int | None) -> tuple[int, str]:
    """`(annual equivalent, basis)` where basis is 'year', 'day' or 'hour'.

    The conversion is an assumption, so the basis travels with the number and every
    caller that shows it says which it was.
    """
    amount = amount or 0
    if amount <= 0:
        return 0, "year"
    if amount < HOUR_RATE_CEILING:
        return round(amount * WORKING_HOURS), "hour"
    if amount < DAY_RATE_CEILING:
        return round(amount * WORKING_DAYS), "day"
    return round(amount), "year"


def _words(text: str) -> str:
    return re.sub(r"[^a-z0-9+#. ]+", " ", (text or "").lower())


def _queries(profile: dict) -> list[str]:
    try:
        return [q.strip().lower() for q in json.loads(profile.get("queries_json") or "[]")
                if q and q.strip()]
    except (json.JSONDecodeError, TypeError):
        return []


def rank_job(job: dict, profile: dict, *, age_days: float | None = None) -> tuple[int, list[str]]:
    """Score one job 0-100 and say why, as a list of short phrases.

    `job` is a plain dict of the columns an adapter fills: title, company, description,
    salary_min/max, salary_disclosed, remote_policy. Anything missing is simply a signal
    that does not fire, so a sparse row scores low rather than crashing.
    """
    title = _words(job.get("title") or "")
    company = _words(job.get("company") or "")
    score = 0.0
    why: list[str] = []

    queries = _queries(profile)
    hit = next((q for q in queries if q in title), None)
    if hit:
        score += TITLE_HIT
        why.append(f"title matches '{hit}'")
        # "Head of AI" is the job; "... reporting to the Head of AI" is not. Treating a
        # match in the first few words as stronger separates the two without parsing.
        if title.startswith(hit) or title.find(hit) <= 12:
            score += TITLE_STRONG
            why.append("match leads the title")
    else:
        # A term appearing only in the body is weak evidence, worth a fraction.
        body = _words(job.get("description") or "")[:4000]
        body_hit = next((q for q in queries if q in body), None)
        if body_hit:
            score += TITLE_HIT * 0.3
            why.append(f"'{body_hit}' in the description only")

    if any(w in title for w in JUNIOR_WORDS):
        score += SENIORITY_WRONG
        why.append("junior-level title")
    elif any(w in title for w in SENIOR_WORDS):
        score += SENIORITY_MATCH
        why.append("senior-level title")

    remote = (job.get("remote_policy") or "unclear").lower()
    if profile.get("remote_only"):
        if remote == "remote":
            score += REMOTE_MATCH
            why.append("remote")
        elif remote == "onsite":
            score += REMOTE_WRONG
            why.append("onsite")

    # Salary is a gradient, not a gate. The old hard cut discarded 276 jobs for
    # advertising a number below the floor while letting through every ad that named no
    # number at all, which penalised exactly the employers who were being transparent.
    min_salary = profile.get("min_salary") or 0
    if job.get("salary_disclosed") and min_salary:
        raw = max(job.get("salary_max") or 0, job.get("salary_min") or 0)
        top, basis = annualise(raw)
        per = "" if basis == "year" else f" ({raw:,.0f} per {basis})"
        if top >= min_salary:
            score += SALARY_ABOVE
            why.append(f"pays at or above the floor{per}")
        elif top > 0:
            shortfall = min(1.0, (min_salary - top) / min_salary)
            score += SALARY_BELOW_MAX * shortfall
            why.append(f"pays about {round(top / min_salary * 100)}% of the floor{per}")
    elif not job.get("salary_disclosed"):
        score += SALARY_UNKNOWN
        why.append("no salary given")

    if any(w in company for w in AGENCY_WORDS):
        score += AGENCY_HINT
        why.append("looks like an agency posting")

    if age_days is not None:
        # Full marks on the day, nothing left after a fortnight.
        score += RECENCY_MAX * max(0.0, 1.0 - age_days / 14.0)

    return max(0, min(100, round(score))), why
