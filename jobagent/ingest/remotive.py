import httpx

from jobagent.ingest.base import RawJob, SearchCriteria, normalize_employment, register


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=30)


@register("remotive")
async def fetch(criteria: SearchCriteria) -> list[RawJob]:
    async with _client() as client:
        resp = await client.get("https://remotive.com/api/remote-jobs",
                                params={"search": criteria.query, "limit": criteria.max_results})
        resp.raise_for_status()
    return [RawJob(
        title=r.get("title", ""), company=r.get("company_name", ""),
        location=r.get("candidate_required_location", "Remote"),
        description=r.get("description", ""), apply_url=r.get("url", ""),
        source="remotive", remote_hint="remote",
        employment_hint=normalize_employment(r.get("job_type")), raw=r)
        for r in resp.json().get("jobs", [])]
