import httpx

from jobagent import config
from jobagent.ingest.base import (AdapterSkip, RawJob, SearchCriteria,
                                  register, remote_hint_from)


def _client(auth=None) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=30, auth=auth)


@register("reed")
async def fetch(criteria: SearchCriteria) -> list[RawJob]:
    key = config.get("REED_API_KEY")
    if not key:
        raise AdapterSkip("reed: REED_API_KEY not configured")
    if "gb" not in criteria.places():
        return []
    params = {"keywords": criteria.query, "resultsToTake": min(criteria.max_results, 100)}
    async with _client(auth=(key, "")) as client:
        resp = await client.get("https://www.reed.co.uk/api/1.0/search", params=params)
        resp.raise_for_status()
    jobs = []
    for r in resp.json().get("results", []):
        smin, smax = r.get("minimumSalary"), r.get("maximumSalary")
        jobs.append(RawJob(
            title=r.get("jobTitle", ""), company=r.get("employerName", ""),
            location=r.get("locationName", ""), description=r.get("jobDescription", ""),
            apply_url=r.get("jobUrl", ""), source="reed", country="gb",
            salary_min=int(smin) if smin else None, salary_max=int(smax) if smax else None,
            salary_currency=r.get("currency") or ("GBP" if smin or smax else None),
            salary_disclosed=bool(smin or smax),
            remote_hint=remote_hint_from(r.get("jobTitle"), r.get("jobDescription")),
            raw=r))
    return jobs
