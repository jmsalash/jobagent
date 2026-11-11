import httpx
from jobagent.ingest import jobserve
from jobagent.ingest.base import SearchCriteria

RSS = """<?xml version="1.0"?><rss><channel>
<item><title>Head of AI - Contract - Remote</title>
<link>https://jobserve.com/j/1</link>
<description>Lead LLM initiatives for a bank.</description></item>
<item><title>Java Developer</title>
<link>https://jobserve.com/j/2</link>
<description>Java role</description></item>
</channel></rss>"""

SCRAPE_HTML = """<html><body>
<a class="jobListItem" href="/gb/en/jobs/1">AI Engineer (Contract)</a>
<a class="jobListItem" href="/gb/en/jobs/2">DBA</a>
</body></html>"""


async def test_rss_mode_filters_by_query(monkeypatch):
    monkeypatch.setattr(jobserve.config, "get",
                        lambda k: "abc123" if k == "JOBSERVE_SHID" else None)
    seen_urls = []

    def handler(req):
        seen_urls.append(str(req.url))
        return httpx.Response(200, text=RSS)

    monkeypatch.setattr(jobserve, "_client",
                        lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    jobs = await jobserve.fetch(SearchCriteria(query="head of ai"))
    assert len(jobs) == 1 and jobs[0].apply_url == "https://jobserve.com/j/1"
    assert jobs[0].employment_hint == "contract" and jobs[0].remote_hint == "remote"
    assert jobs[0].country == "gb" and jobs[0].source == "jobserve"
    assert "MySearchRSS.aspx" in seen_urls[0] and "shid=abc123" in seen_urls[0]


async def test_scrape_mode_without_shid(monkeypatch):
    monkeypatch.setattr(jobserve.config, "get", lambda k: None)
    monkeypatch.setattr(jobserve, "_client",
                        lambda: httpx.AsyncClient(
                            transport=httpx.MockTransport(lambda r: httpx.Response(200, text=SCRAPE_HTML))))
    jobs = await jobserve.fetch(SearchCriteria(query="ai engineer"))
    assert len(jobs) == 1 and jobs[0].apply_url == "https://www.jobserve.com/gb/en/jobs/1"
    assert jobs[0].employment_hint == "contract"


async def test_scrape_mode_unrecognized_markup_returns_empty(monkeypatch):
    monkeypatch.setattr(jobserve.config, "get", lambda k: None)
    monkeypatch.setattr(jobserve, "_client",
                        lambda: httpx.AsyncClient(
                            transport=httpx.MockTransport(lambda r: httpx.Response(200, text="<html>new design</html>"))))
    assert await jobserve.fetch(SearchCriteria(query="ai")) == []


async def test_non_200_returns_empty(monkeypatch):
    monkeypatch.setattr(jobserve.config, "get", lambda k: "abc123")
    monkeypatch.setattr(jobserve, "_client",
                        lambda: httpx.AsyncClient(
                            transport=httpx.MockTransport(lambda r: httpx.Response(503))))
    assert await jobserve.fetch(SearchCriteria(query="ai")) == []


async def test_rss_mode_malformed_xml_returns_empty(monkeypatch):
    """RSS mode with 200 response but malformed XML (e.g., stale SHID serving HTML error) returns [] without raising."""
    monkeypatch.setattr(jobserve.config, "get",
                        lambda k: "stale_shid" if k == "JOBSERVE_SHID" else None)

    def handler(req):
        # Unclosed tag makes it invalid XML that ET.fromstring will reject
        return httpx.Response(200, text="<html><body>Search expired</body>")

    monkeypatch.setattr(jobserve, "_client",
                        lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    jobs = await jobserve.fetch(SearchCriteria(query="ai"))
    assert jobs == []
