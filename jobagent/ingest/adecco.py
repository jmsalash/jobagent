"""Best-effort scraper for adecco.es search results. Markup drifts; on any
unrecognized structure this returns [] (spec: best-effort sources log and skip)."""
import re

import httpx

from jobagent.ingest.base import RawJob, SearchCriteria, register, remote_hint_from

BASE = "https://www.adecco.es"


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=30, headers={"User-Agent": "Mozilla/5.0"}, follow_redirects=True)


CARD = re.compile(
    r'class="offer-title"\s+href="(?P<href>[^"]+)"[^>]*>(?P<title>[^<]+)</a>\s*'
    r'<span class="offer-company">(?P<company>[^<]*)</span>\s*'
    r'<span class="offer-location">(?P<location>[^<]*)</span>', re.S)


@register("adecco")
async def fetch(criteria: SearchCriteria) -> list[RawJob]:
    async with _client() as client:
        resp = await client.get(f"{BASE}/ofertas-empleo",
                                params={"palabraClave": criteria.query})
        if resp.status_code != 200:
            return []
    jobs = []
    for m in CARD.finditer(resp.text):
        title = m.group("title").strip()
        if not all(t in title.lower() for t in criteria.query.lower().split()):
            continue
        jobs.append(RawJob(
            title=title, company=m.group("company").strip(),
            location=m.group("location").strip(), description="",
            apply_url=BASE + m.group("href"), source="adecco", country="es",
            remote_hint=remote_hint_from(title, m.group("location"))))
        if len(jobs) >= criteria.max_results:
            break
    return jobs
