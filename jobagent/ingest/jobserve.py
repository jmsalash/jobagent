"""JobServe (UK IT/contract board). Preferred: saved-search RSS via JOBSERVE_SHID in
.env (create a saved search on jobserve.com and copy its shid). Fallback: best-effort
HTML scrape; markup drifts, so unrecognized structure returns [] (spec: best-effort)."""
import logging
import re
import xml.etree.ElementTree as ET

import httpx

from jobagent import config
from jobagent.ingest.base import RawJob, SearchCriteria, register, remote_hint_from

log = logging.getLogger("jobagent.ingest")

BASE = "https://www.jobserve.com"


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=30, headers={"User-Agent": "Mozilla/5.0"},
                             follow_redirects=True)


def _matches(text: str, query: str) -> bool:
    t = text.lower()
    return all(term in t for term in query.lower().split())


def _employment_hint(*texts: str) -> str:
    blob = " ".join(texts).lower()
    return "contract" if re.search(r"\bcontract\b", blob) else "unclear"


CARD = re.compile(r'class="jobListItem"\s+href="(?P<href>[^"]+)"[^>]*>(?P<title>[^<]+)</a>', re.S)


@register("jobserve")
async def fetch(criteria: SearchCriteria) -> list[RawJob]:
    shid = config.get("JOBSERVE_SHID")
    async with _client() as client:
        if shid:
            resp = await client.get(f"{BASE}/MySearchRSS.aspx", params={"shid": shid})
            if resp.status_code != 200:
                return []
            jobs = []
            try:
                root = ET.fromstring(resp.text)
            except ET.ParseError as e:
                log.warning("jobserve RSS parse failed: %s", e)
                return []
            for item in root.iter("item"):
                title = (item.findtext("title") or "").strip()
                desc = (item.findtext("description") or "").strip()
                if not _matches(title, criteria.query):
                    continue
                jobs.append(RawJob(
                    title=title, company="", location="UK",
                    description=desc, apply_url=item.findtext("link") or "",
                    source="jobserve", country="gb",
                    remote_hint=remote_hint_from(title, desc),
                    employment_hint=_employment_hint(title, desc)))
                if len(jobs) >= criteria.max_results:
                    break
            return jobs
        resp = await client.get(f"{BASE}/gb/en/JobSearch.aspx",
                                params={"q": criteria.query})
        if resp.status_code != 200:
            return []
        jobs = []
        for m in CARD.finditer(resp.text):
            title = m.group("title").strip()
            if not _matches(title, criteria.query):
                continue
            jobs.append(RawJob(
                title=title, company="", location="UK", description="",
                apply_url=BASE + m.group("href"), source="jobserve", country="gb",
                remote_hint=remote_hint_from(title),
                employment_hint=_employment_hint(title)))
            if len(jobs) >= criteria.max_results:
                break
        return jobs
