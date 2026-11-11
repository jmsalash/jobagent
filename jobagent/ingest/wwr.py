import logging
import xml.etree.ElementTree as ET

import httpx

from jobagent.ingest.base import RawJob, SearchCriteria, register

log = logging.getLogger("jobagent.ingest")

FEEDS = [
    "https://weworkremotely.com/categories/remote-programming-jobs.rss",
    "https://weworkremotely.com/categories/remote-devops-sysadmin-jobs.rss",
    "https://weworkremotely.com/categories/remote-management-and-finance-jobs.rss",
]


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=30, headers={"User-Agent": "jobagent"})


@register("wwr")
async def fetch(criteria: SearchCriteria) -> list[RawJob]:
    terms = criteria.query.lower().split()
    jobs: list[RawJob] = []
    seen: set[str] = set()
    async with _client() as client:
        for feed in FEEDS:
            resp = await client.get(feed)
            if resp.status_code != 200:
                continue
            try:
                root = ET.fromstring(resp.text)
            except ET.ParseError as e:
                log.warning("wwr feed parse failed for %s: %s", feed, e)
                continue
            for item in root.iter("item"):
                title_full = (item.findtext("title") or "").strip()
                company, _, title = title_full.partition(":")
                blob = title_full.lower()
                if not all(t in blob for t in terms):
                    continue
                link = item.findtext("link") or ""
                if link in seen:
                    continue
                seen.add(link)
                jobs.append(RawJob(
                    title=title.strip() or title_full, company=company.strip(),
                    location=(item.findtext("region") or "Remote").strip(),
                    description=item.findtext("description") or "",
                    apply_url=link, source="wwr",
                    remote_hint="remote"))
                if len(jobs) >= criteria.max_results:
                    return jobs
    return jobs
