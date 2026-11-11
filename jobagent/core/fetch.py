import re

import httpx
from bs4 import BeautifulSoup

from jobagent.core import browser
from jobagent.core.ats_fetch import fetch_posting

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/127.0 Safari/537.36"
PASTE_HINT = "could not read the ad from this URL; paste the ad text instead"


class FetchError(Exception):
    pass


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(headers={"User-Agent": UA}, follow_redirects=True, timeout=30)


async def fetch_ad(url: str) -> str:
    async with _client() as client:
        # Ashby, Greenhouse, Lever and Workable render their pages in the browser, so a
        # plain GET returns an empty shell. They all publish the same posting as JSON,
        # which is better copy anyway: the employer's own words with no navigation,
        # cookie banner or "similar jobs" list mixed in. Falls through when the URL is
        # not one of theirs, or when their API does not answer.
        posting = await fetch_posting(client, url)
        if posting:
            return posting
        try:
            resp = await client.get(url)
        except httpx.HTTPError as e:
            # A timeout says nothing in str(e); it is also what bot shields do to clients
            # that are not a real browser (some large employers' careers sites).
            if isinstance(e, httpx.TimeoutException):
                reason = "the site never answered; it may block automated reading"
            else:
                reason = f"network error: {e or type(e).__name__}"
            return await _via_browser(url, reason)
    if resp.status_code != 200:
        return await _via_browser(url, f"HTTP {resp.status_code}")
    text = page_text(resp.text)
    if len(text) < 200:
        return await _via_browser(url, "page has almost no text; likely JS-rendered")
    return text


BLOCKED = ("access denied", "request unsuccessful", "are you a robot", "verify you are human",
           "enable javascript and cookies")


def page_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "nav", "footer", "header", "noscript"]):
        tag.decompose()
    return re.sub(r"\n{3,}", "\n\n", soup.get_text("\n", strip=True))


async def _via_browser(url: str, reason: str) -> str:
    """Second try, in a real browser, for sites that turn plain requests away. Raises
    with the first reason when there is no browser or it fares no better."""
    if not browser.available():
        raise FetchError(f"{PASTE_HINT} ({reason})")
    text = page_text(await browser.page_html(url))
    if len(text) < 200 or (len(text) < 1500 and any(b in text.lower() for b in BLOCKED)):
        raise FetchError(f"{PASTE_HINT} ({reason}; a browser could not read it either)")
    return text
