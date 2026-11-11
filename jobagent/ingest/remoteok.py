import httpx

from jobagent.ingest.base import RawJob, SearchCriteria, register


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=30, headers={"User-Agent": "jobagent"})


@register("remoteok")
async def fetch(criteria: SearchCriteria) -> list[RawJob]:
    async with _client() as client:
        resp = await client.get("https://remoteok.com/api")
        resp.raise_for_status()
    terms = criteria.query.lower().split()
    jobs = []
    for r in resp.json():
        if "position" not in r:
            continue  # first element is a legal notice
        blob = " ".join([r.get("position", ""), " ".join(r.get("tags", []))]).lower()
        if not all(t in blob for t in terms):
            continue
        smin, smax = r.get("salary_min"), r.get("salary_max")
        jobs.append(RawJob(
            title=r.get("position", ""), company=r.get("company", ""),
            location=r.get("location") or "Remote", description=r.get("description", ""),
            apply_url=r.get("url", ""), source="remoteok", remote_hint="remote",
            salary_min=int(smin) if smin else None, salary_max=int(smax) if smax else None,
            salary_currency="USD" if smin or smax else None,
            salary_disclosed=bool(smin or smax), raw=r))
        if len(jobs) >= criteria.max_results:
            break
    return jobs
