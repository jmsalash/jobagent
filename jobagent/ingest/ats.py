import logging
import re

import httpx

from jobagent.ingest.base import (AdapterSkip, RawJob, SearchCriteria,
                                  normalize_employment, register, remote_hint_from)

log = logging.getLogger("jobagent.ingest")


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=30, headers={"User-Agent": "jobagent"})


def _strip_html(text: str) -> str:
    return re.sub(r"<[^>]+>", " ", text or "").strip()


def _matches(title: str, query: str) -> bool:
    t = title.lower()
    return all(term in t for term in query.lower().split())


async def _greenhouse(client, company, criteria):
    resp = await client.get(
        f"https://boards-api.greenhouse.io/v1/boards/{company['board_token']}/jobs",
        params={"content": "true"})
    resp.raise_for_status()
    return [RawJob(title=j["title"], company=company["name"],
                   location=(j.get("location") or {}).get("name", ""),
                   description=_strip_html(j.get("content", "")),
                   apply_url=j.get("absolute_url", ""), source="ats",
                   remote_hint=remote_hint_from(j["title"], (j.get("location") or {}).get("name")))
            for j in resp.json().get("jobs", []) if _matches(j.get("title", ""), criteria.query)]


async def _lever(client, company, criteria):
    resp = await client.get(f"https://api.lever.co/v0/postings/{company['board_token']}",
                            params={"mode": "json"})
    resp.raise_for_status()
    return [RawJob(title=j["text"], company=company["name"],
                   location=(j.get("categories") or {}).get("location", ""),
                   description=j.get("descriptionPlain", ""),
                   apply_url=j.get("hostedUrl", ""), source="ats",
                   remote_hint=remote_hint_from(j["text"], (j.get("categories") or {}).get("location")),
                   employment_hint=normalize_employment((j.get("categories") or {}).get("commitment")))
            for j in resp.json() if _matches(j.get("text", ""), criteria.query)]


async def _ashby(client, company, criteria):
    resp = await client.get(
        f"https://api.ashbyhq.com/posting-api/job-board/{company['board_token']}")
    resp.raise_for_status()
    return [RawJob(title=j["title"], company=company["name"], location=j.get("location", ""),
                   description=_strip_html(j.get("descriptionHtml", "")),
                   apply_url=j.get("jobUrl", ""), source="ats",
                   remote_hint="remote" if j.get("isRemote") else remote_hint_from(j.get("location")),
                   employment_hint=normalize_employment(j.get("employmentType")))
            for j in resp.json().get("jobs", []) if _matches(j.get("title", ""), criteria.query)]


async def _workable(client, company, criteria):
    resp = await client.get(
        f"https://apply.workable.com/api/v1/widget/accounts/{company['board_token']}",
        params={"details": "true"})
    resp.raise_for_status()
    return [RawJob(title=j["title"], company=company["name"],
                   location=", ".join(x for x in [j.get("city"), j.get("country")] if x),
                   description=_strip_html(j.get("description", "")),
                   apply_url=j.get("url", ""), source="ats",
                   remote_hint=remote_hint_from(j.get("title"), j.get("city")))
            for j in resp.json().get("jobs", []) if _matches(j.get("title", ""), criteria.query)]


_HANDLERS = {"greenhouse": _greenhouse, "lever": _lever, "ashby": _ashby, "workable": _workable}


@register("ats")
async def fetch(criteria: SearchCriteria, companies: list[dict] | None = None) -> list[RawJob]:
    if not companies:
        raise AdapterSkip("ats: no companies configured")
    jobs: list[RawJob] = []
    async with _client() as client:
        for company in companies:
            handler = _HANDLERS.get(company.get("ats_type", ""))
            if handler is None:
                log.warning("ats: unknown ats_type for %s", company.get("name"))
                continue
            token = company.get("board_token")
            if not token:
                log.warning("ats: missing board_token for %s", company.get("name"))
                continue
            try:
                jobs.extend(await handler(client, company, criteria))
            except Exception as e:  # noqa: BLE001 - one company must not kill the poll
                log.warning("ats: %s failed: %s", company.get("name"), e)
    return jobs
