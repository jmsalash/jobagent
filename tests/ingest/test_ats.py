import httpx
import pytest
from jobagent.ingest import ats
from jobagent.ingest.base import AdapterSkip, SearchCriteria

GH = {"jobs": [{"title": "Head of AI", "absolute_url": "https://gh/1",
                "location": {"name": "Remote - Europe"}, "content": "Own the AI roadmap"}]}
LEVER = [{"text": "AI Lead", "hostedUrl": "https://lever/2",
          "categories": {"location": "London", "commitment": "Full-time"},
          "descriptionPlain": "Lead ML systems"}]
ASHBY = {"jobs": [{"title": "Head of AI", "jobUrl": "https://ashby/3",
                   "location": "Madrid", "isRemote": True, "employmentType": "FullTime",
                   "descriptionHtml": "<p>AI platform lead</p>"}]}
WORKABLE = {"jobs": [{"title": "AI Manager", "url": "https://wk/4", "city": "Berlin",
                      "country": "Germany", "description": "Manage AI team"}]}


def _router():
    def handler(req):
        u = str(req.url)
        if "greenhouse" in u:
            return httpx.Response(200, json=GH)
        if "lever" in u:
            return httpx.Response(200, json=LEVER)
        if "ashby" in u:
            return httpx.Response(200, json=ASHBY)
        if "workable" in u:
            return httpx.Response(200, json=WORKABLE)
        return httpx.Response(404)
    return httpx.MockTransport(handler)


COMPANIES = [
    {"name": "GhCo", "ats_type": "greenhouse", "board_token": "ghco"},
    {"name": "LvCo", "ats_type": "lever", "board_token": "lvco"},
    {"name": "AshCo", "ats_type": "ashby", "board_token": "ashco"},
    {"name": "WkCo", "ats_type": "workable", "board_token": "wkco"},
]


async def test_ats_polls_all_types(monkeypatch):
    monkeypatch.setattr(ats, "_client", lambda: httpx.AsyncClient(transport=_router()))
    jobs = await ats.fetch(SearchCriteria(query="ai"), companies=COMPANIES)
    by_source_company = {j.company for j in jobs}
    assert by_source_company == {"GhCo", "LvCo", "AshCo", "WkCo"}
    gh = next(j for j in jobs if j.company == "GhCo")
    assert gh.remote_hint == "remote" and gh.source == "ats"
    lv = next(j for j in jobs if j.company == "LvCo")
    assert lv.employment_hint == "full_time"


async def test_ats_query_filters(monkeypatch):
    monkeypatch.setattr(ats, "_client", lambda: httpx.AsyncClient(transport=_router()))
    jobs = await ats.fetch(SearchCriteria(query="astronaut"), companies=COMPANIES)
    assert jobs == []


async def test_ats_failing_company_skipped(monkeypatch):
    def handler(req):
        if "greenhouse" in str(req.url):
            return httpx.Response(500)
        return httpx.Response(200, json=LEVER)
    monkeypatch.setattr(ats, "_client",
                        lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    jobs = await ats.fetch(SearchCriteria(query="ai"), companies=COMPANIES[:2])
    assert {j.company for j in jobs} == {"LvCo"}


async def test_ats_skip_without_companies():
    with pytest.raises(AdapterSkip):
        await ats.fetch(SearchCriteria(query="ai"), companies=[])


async def test_ats_unknown_ats_type_skipped(monkeypatch):
    """Unknown ATS type is skipped, valid companies still processed"""
    monkeypatch.setattr(ats, "_client", lambda: httpx.AsyncClient(transport=_router()))
    companies = [
        {"name": "UnknownCo", "ats_type": "taleo", "board_token": "x"},
        {"name": "LvCo", "ats_type": "lever", "board_token": "lvco"},
    ]
    jobs = await ats.fetch(SearchCriteria(query="ai"), companies=companies)
    assert {j.company for j in jobs} == {"LvCo"}


async def test_ats_missing_board_token_skipped(monkeypatch):
    """Company missing board_token is skipped, others unaffected"""
    monkeypatch.setattr(ats, "_client", lambda: httpx.AsyncClient(transport=_router()))
    companies = [
        {"name": "MissingTokenCo", "ats_type": "lever"},
        {"name": "AshCo", "ats_type": "ashby", "board_token": "ashco"},
    ]
    jobs = await ats.fetch(SearchCriteria(query="ai"), companies=companies)
    assert {j.company for j in jobs} == {"AshCo"}
