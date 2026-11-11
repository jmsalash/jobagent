import html
import re

import httpx

from jobagent.ingest.base import RawJob, SearchCriteria, register, remote_hint_from

ALGOLIA = "https://hn.algolia.com/api/v1"


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=30)


def _strip(text: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "\n", text)).strip()


@register("hn")
async def fetch(criteria: SearchCriteria) -> list[RawJob]:
    async with _client() as client:
        story = await client.get(f"{ALGOLIA}/search_by_date", params={
            "tags": "story,author_whoishiring", "query": "who is hiring", "hitsPerPage": 1})
        story.raise_for_status()
        hits = story.json().get("hits", [])
        if not hits:
            return []
        story_id = hits[0]["objectID"]
        comments = await client.get(f"{ALGOLIA}/search", params={
            "tags": f"comment,story_{story_id}", "query": criteria.query,
            "hitsPerPage": min(criteria.max_results, 100)})
        comments.raise_for_status()
    jobs = []
    for c in comments.json().get("hits", []):
        text = _strip(c.get("comment_text") or "")
        if not text:
            continue
        first = text.splitlines()[0][:120]
        company = first.split("|")[0].strip() or first
        jobs.append(RawJob(
            title=first, company=company, location="",
            description=text,
            apply_url=f"https://news.ycombinator.com/item?id={c['objectID']}",
            source="hn", remote_hint=remote_hint_from(text)))
    return jobs
