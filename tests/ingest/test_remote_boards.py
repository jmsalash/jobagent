import httpx
from jobagent.ingest import remoteok, remotive, wwr
from jobagent.ingest.base import SearchCriteria

REMOTIVE = {"jobs": [{"title": "Head of AI", "company_name": "Remote Co",
                      "candidate_required_location": "Worldwide",
                      "url": "https://remotive/1", "description": "desc", "job_type": "full_time"}]}
REMOTEOK = [{"legal": "notice"},
            {"position": "ML Lead", "company": "OK Co", "location": "Worldwide",
             "url": "https://remoteok/2", "description": "ml desc",
             "salary_min": 90000, "salary_max": 120000, "tags": ["machine learning"]}]
WWR_RSS = """<?xml version="1.0"?><rss><channel>
<item><title>Acme: Head of AI</title><region>Anywhere in the World</region>
<link>https://wwr/3</link><description>lead ai</description></item>
<item><title>Other: Sales Rep</title><region>USA Only</region>
<link>https://wwr/4</link><description>sell things</description></item>
</channel></rss>"""


def _json(payload):
    return httpx.MockTransport(lambda req: httpx.Response(200, json=payload))


async def test_remotive(monkeypatch):
    monkeypatch.setattr(remotive, "_client", lambda: httpx.AsyncClient(transport=_json(REMOTIVE)))
    jobs = await remotive.fetch(SearchCriteria(query="head of ai"))
    assert jobs[0].company == "Remote Co" and jobs[0].remote_hint == "remote"
    assert jobs[0].employment_hint == "full_time" and jobs[0].source == "remotive"


async def test_remoteok_filters_by_query(monkeypatch):
    monkeypatch.setattr(remoteok, "_client", lambda: httpx.AsyncClient(transport=_json(REMOTEOK)))
    jobs = await remoteok.fetch(SearchCriteria(query="machine learning"))
    assert len(jobs) == 1 and jobs[0].salary_disclosed and jobs[0].salary_max == 120000
    assert (await remoteok.fetch(SearchCriteria(query="accountant"))) == []


async def test_wwr_parses_rss_and_filters(monkeypatch):
    monkeypatch.setattr(wwr, "_client", lambda: httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, text=WWR_RSS))))
    jobs = await wwr.fetch(SearchCriteria(query="head of ai"))
    assert len(jobs) == 1 and jobs[0].company == "Acme" and jobs[0].title == "Head of AI"


async def test_wwr_skips_feed_with_malformed_xml(monkeypatch):
    # jobserve already guards this exact failure mode (ET.ParseError on 200 with bad
    # markup); wwr must do the same per-feed instead of raising and losing every feed.
    def handler(req):
        if str(req.url) == wwr.FEEDS[0]:
            return httpx.Response(200, text="<html><body>Search expired</body>")  # unclosed tag
        return httpx.Response(200, text=WWR_RSS)

    monkeypatch.setattr(wwr, "_client",
                        lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    jobs = await wwr.fetch(SearchCriteria(query="head of ai"))
    assert len(jobs) == 1 and jobs[0].company == "Acme" and jobs[0].title == "Head of AI"
