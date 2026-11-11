"""Read a single ad from an ATS by its own API, rather than scraping its page.

Ashby, Greenhouse, Lever, Workable and Capgemini's own site all render their job pages in the browser, so a
plain GET returns an empty shell and the generic fetcher correctly refuses it. All four
also publish the same posting as JSON at a predictable address derived from the URL they pasted. That is a better source than the rendered page anyway: it is the employer's own
text, with no navigation, cookie banner or "similar jobs" list mixed in.

Anything not recognised here falls through to the generic HTML fetcher.
"""
import re

_ASHBY = re.compile(r"^https?://jobs\.ashbyhq\.com/([^/?#]+)/([0-9a-f-]{36})", re.I)
_GREENHOUSE = re.compile(
    r"^https?://(?:boards|job-boards)\.greenhouse\.io/(?:embed/job_app\?for=)?([^/?#]+)"
    r"(?:/jobs/(\d+))?", re.I)
_GREENHOUSE_ID = re.compile(r"[?&]gh_jid=(\d+)|/jobs/(\d+)", re.I)
_LEVER = re.compile(r"^https?://jobs\.(?:eu\.)?lever\.co/([^/?#]+)/([0-9a-f-]{36})", re.I)
# capgemini.com/jobs/<id>/<slug>: the page is filled in by script from Capgemini's own
# job API, so a plain GET only sees the navigation.
_CAPGEMINI = re.compile(r"^https?://(?:www\.)?capgemini\.com/(?:[a-z]{2}-[a-z]{2}/)?jobs/([^/?#]+)", re.I)
_WORKABLE = re.compile(r"^https?://(?:apply|jobs)\.workable\.com/([^/?#]+)/j/([0-9A-F]+)", re.I)


def _text(*parts: str) -> str:
    return "\n\n".join(p.strip() for p in parts if p and p.strip())


def _strip_html(html: str) -> str:
    html = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", html or "")
    html = re.sub(r"(?i)<(br|/p|/div|/li|/h[1-6])[^>]*>", "\n", html)
    return re.sub(r"[ \t]{2,}", " ", re.sub(r"<[^>]+>", "", html)).strip()


async def _ashby_posting(client, org: str, posting_id: str) -> str | None:
    resp = await client.get(f"https://api.ashbyhq.com/posting-api/job-board/{org}",
                            params={"includeCompensation": "true"})
    if resp.status_code != 200:
        return None
    for j in resp.json().get("jobs", []):
        if str(j.get("id", "")).lower() != posting_id.lower():
            continue
        comp = j.get("compensation") or {}
        summary = comp.get("compensationTierSummary") or ""
        # Joined from what is actually present: an absent workplaceType used to render
        # the literal word "None" into the ad text the analyser reads.
        facts = " · ".join(str(x) for x in (
            j.get("location"), j.get("workplaceType"), j.get("employmentType")) if x)
        return _text(
            j.get("title", ""),
            facts,
            f"Compensation: {summary}" if summary else "",
            j.get("descriptionPlain") or _strip_html(j.get("descriptionHtml", "")),
        )
    return None


async def _greenhouse_posting(client, org: str, posting_id: str) -> str | None:
    resp = await client.get(f"https://boards-api.greenhouse.io/v1/boards/{org}/jobs/{posting_id}")
    if resp.status_code != 200:
        return None
    j = resp.json()
    return _text(j.get("title", ""), (j.get("location") or {}).get("name", ""),
                 _strip_html(j.get("content", "")))


async def _lever_posting(client, org: str, posting_id: str) -> str | None:
    resp = await client.get(f"https://api.lever.co/v0/postings/{org}/{posting_id}")
    if resp.status_code != 200:
        return None
    j = resp.json()
    cats = j.get("categories") or {}
    body = j.get("descriptionPlain") or _strip_html(j.get("description", ""))
    extras = "\n\n".join(
        _text(s.get("text", ""), _strip_html(s.get("content", "")))
        for s in j.get("lists", []) if isinstance(s, dict))
    return _text(j.get("text", ""),
                 " · ".join(x for x in (cats.get("location"), cats.get("commitment")) if x),
                 body, extras)


async def _workable_posting(client, org: str, posting_id: str) -> str | None:
    resp = await client.get(
        f"https://apply.workable.com/api/v1/widget/accounts/{org}", params={"details": "true"})
    if resp.status_code != 200:
        return None
    for j in resp.json().get("jobs", []):
        if str(j.get("shortcode", "")).upper() != posting_id.upper():
            continue
        return _text(j.get("title", ""),
                     ", ".join(x for x in (j.get("city"), j.get("country")) if x),
                     _strip_html(j.get("description", "")),
                     _strip_html(j.get("requirements", "")),
                     _strip_html(j.get("benefits", "")))
    return None


async def _capgemini_posting(client, _org: str, posting_id: str) -> str | None:
    resp = await client.get(f"https://cg-jobstream-api.azurewebsites.net/api/job-search/{posting_id}")
    if resp.status_code != 200:
        return None
    j = resp.json()
    return _text(j.get("title", ""),
                 " · ".join(str(x) for x in (j.get("brand"), j.get("location"),
                                             j.get("contract_type")) if x),
                 _strip_html(j.get("description", "")))


def route(url: str) -> tuple | None:
    """(handler, org, posting_id) for a URL this module can read, else None."""
    m = _ASHBY.match(url)
    if m:
        return _ashby_posting, m.group(1), m.group(2)
    m = _LEVER.match(url)
    if m:
        return _lever_posting, m.group(1), m.group(2)
    m = _WORKABLE.match(url)
    if m:
        return _workable_posting, m.group(1), m.group(2)
    m = _CAPGEMINI.match(url)
    if m:
        return _capgemini_posting, "capgemini", m.group(1)
    m = _GREENHOUSE.match(url)
    if m:
        # Greenhouse carries the posting id in the path or in a gh_jid parameter,
        # depending on whether the link came from the board or from an embed.
        ids = _GREENHOUSE_ID.search(url)
        posting_id = m.group(2) or (ids and (ids.group(1) or ids.group(2)))
        if posting_id:
            return _greenhouse_posting, m.group(1), posting_id
    return None


async def fetch_posting(client, url: str) -> str | None:
    """The ad's own text from its ATS API, or None to let the caller scrape the page.

    Never raises: a changed API or an unlisted posting is a reason to fall back to the
    generic fetcher, not a reason to fail the submission.
    """
    routed = route(url)
    if routed is None:
        return None
    handler, org, posting_id = routed
    try:
        text = await handler(client, org, posting_id)
    except Exception:  # noqa: BLE001 - any failure here just means "scrape it instead"
        return None
    return text if text and len(text) >= 200 else None
