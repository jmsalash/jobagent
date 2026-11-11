import httpx
from jobagent.ingest import hn
from jobagent.ingest.base import SearchCriteria

STORY = {"hits": [{"objectID": "999", "title": "Ask HN: Who is hiring? (August 2026)"}]}
COMMENTS = {"hits": [{
    "objectID": "1001",
    "comment_text": "Acme AI | Head of AI | Remote (Europe)<p>We build LLM agents. "
                    "Looking for a hands-on AI leader.</p>"}]}


def _transport():
    def handler(req):
        if "search_by_date" in str(req.url):
            return httpx.Response(200, json=STORY)
        return httpx.Response(200, json=COMMENTS)
    return httpx.MockTransport(handler)


async def test_hn_two_step_fetch(monkeypatch):
    monkeypatch.setattr(hn, "_client", lambda: httpx.AsyncClient(transport=_transport()))
    jobs = await hn.fetch(SearchCriteria(query="head of ai"))
    j = jobs[0]
    assert j.company == "Acme AI" and "LLM agents" in j.description
    assert j.apply_url.endswith("id=1001") and j.remote_hint == "remote"
    assert "<p>" not in j.description


async def test_hn_empty_story_hits(monkeypatch):
    """Empty story hits → fetch returns [] (comment search must not matter)"""
    def transport_empty_story():
        def handler(req):
            if "search_by_date" in str(req.url):
                return httpx.Response(200, json={"hits": []})
            return httpx.Response(200, json=COMMENTS)
        return httpx.MockTransport(handler)

    monkeypatch.setattr(hn, "_client", lambda: httpx.AsyncClient(transport=transport_empty_story()))
    jobs = await hn.fetch(SearchCriteria(query="head of ai"))
    assert jobs == []


async def test_hn_company_fallback_no_pipe(monkeypatch):
    """Company fallback when first line has no "|": company equals whole first line"""
    def transport_no_pipe():
        def handler(req):
            if "search_by_date" in str(req.url):
                return httpx.Response(200, json=STORY)
            return httpx.Response(200, json={"hits": [{
                "objectID": "1002",
                "comment_text": "Senior Python Developer at TechCorp\nWe are hiring!"}]})
        return httpx.MockTransport(handler)

    monkeypatch.setattr(hn, "_client", lambda: httpx.AsyncClient(transport=transport_no_pipe()))
    jobs = await hn.fetch(SearchCriteria(query="python"))
    j = jobs[0]
    assert j.company == "Senior Python Developer at TechCorp"
    assert j.title == "Senior Python Developer at TechCorp"


async def test_hn_title_truncation_120_chars(monkeypatch):
    """Title truncation: first line exceeding 120 chars yields title of exactly 120 chars"""
    long_title = "A" * 150  # 150 chars, exceeds 120 char limit
    def transport_long():
        def handler(req):
            if "search_by_date" in str(req.url):
                return httpx.Response(200, json=STORY)
            return httpx.Response(200, json={"hits": [{
                "objectID": "1003",
                "comment_text": f"{long_title}\nWe have an opportunity."}]})
        return httpx.MockTransport(handler)

    monkeypatch.setattr(hn, "_client", lambda: httpx.AsyncClient(transport=transport_long()))
    jobs = await hn.fetch(SearchCriteria(query="opportunity"))
    j = jobs[0]
    assert len(j.title) == 120
    assert j.title == "A" * 120
