import httpx
import pytest
from jobagent.ingest import reed
from jobagent.ingest.base import AdapterSkip, SearchCriteria

PAYLOAD = {"results": [{
    "jobTitle": "Technical BA", "employerName": "BigBank",
    "locationName": "London", "minimumSalary": 60000, "maximumSalary": 75000,
    "currency": "GBP", "jobUrl": "https://reed/j/2",
    "jobDescription": "Requirements gathering for risk reporting"}]}


async def test_fetch_maps_fields(monkeypatch):
    monkeypatch.setattr(reed.config, "get", lambda k: "key" if k == "REED_API_KEY" else None)
    monkeypatch.setattr(reed, "_client",
                        lambda auth=None: httpx.AsyncClient(
                            transport=httpx.MockTransport(lambda r: httpx.Response(200, json=PAYLOAD))))
    jobs = await reed.fetch(SearchCriteria(query="business analyst", country="gb"))
    assert jobs[0].company == "BigBank" and jobs[0].salary_max == 75000
    assert jobs[0].salary_disclosed and jobs[0].source == "reed"


async def test_reed_returns_empty_for_non_uk(monkeypatch):
    # Non-UK is a per-criteria empty result, not a source-level AdapterSkip: with
    # queries [q1, q2] x countries [gb, es], an AdapterSkip on (q1, es) would abort
    # the whole source and (q2, gb) would never be fetched (see autorun._fetch_all).
    monkeypatch.setattr(reed.config, "get", lambda k: "key")
    assert await reed.fetch(SearchCriteria(query="x", country="es")) == []


async def test_skip_without_key(monkeypatch):
    monkeypatch.setattr(reed.config, "get", lambda k: None)
    with pytest.raises(AdapterSkip):
        await reed.fetch(SearchCriteria(query="x", country="gb"))
