import types

import httpx
from jobagent.ingest import adzuna, jobspy_adapter, reed
from jobagent.ingest.base import SearchCriteria
from jobagent.ingest.countries import EU, expand, region_name, share


def test_expand_opens_eu_and_drops_duplicates():
    got = expand(["es", "eu", "UK", "ch"])
    assert got[0] == "es" and got.count("es") == 1
    assert set(EU) <= set(got) and "gb" in got and "ch" in got and "uk" not in got


def test_share_splits_one_budget():
    assert share(50, 27) == 10 and share(50, 2) == 25 and share(50, 0) == 50


def test_region_name():
    assert region_name(["es"]) == "Spain"
    assert region_name(expand(["eu"])) == "Europe"


async def test_adzuna_goes_through_supported_countries_with_a_shared_budget(monkeypatch):
    seen = []

    def handler(req):
        seen.append((req.url.path.split("/")[4], int(req.url.params["results_per_page"])))
        return httpx.Response(200, json={"results": [{"title": "t", "company": {"display_name": "c"}}]})

    monkeypatch.setattr(adzuna.config, "get", lambda k: "x")
    monkeypatch.setattr(adzuna, "_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    jobs = await adzuna.fetch(SearchCriteria(query="ai", countries=["es", "pt", "de"]))
    assert [c for c, _ in seen] == ["es", "de"]  # no Adzuna Portugal
    assert all(n == 25 for _, n in seen)
    assert {j.country for j in jobs} == {"es", "de"}


async def test_adzuna_one_country_failing_keeps_the_others(monkeypatch):
    def handler(req):
        if "/es/" in req.url.path:
            return httpx.Response(500)
        return httpx.Response(200, json={"results": [{"title": "t"}]})

    monkeypatch.setattr(adzuna.config, "get", lambda k: "x")
    monkeypatch.setattr(adzuna, "_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    jobs = await adzuna.fetch(SearchCriteria(query="ai", countries=["es", "de"]))
    assert [j.country for j in jobs] == ["de"]


async def test_jobspy_indeed_per_country_and_one_google_search(monkeypatch):
    calls = []

    class DF:
        def to_dict(self, orient):
            return [{"title": "t", "company": "c"}]

    def scrape(**kw):
        calls.append(kw)
        return DF()

    monkeypatch.setattr(jobspy_adapter, "_import_jobspy", lambda: types.SimpleNamespace(scrape_jobs=scrape))
    jobs = await jobspy_adapter.fetch(SearchCriteria(query="ai", countries=expand(["eu"])))
    indeed = [c for c in calls if c["site_name"] == ["indeed"]]
    google = [c for c in calls if c["site_name"] == ["google"]]
    assert len(indeed) == len(EU) and len(google) == 1
    assert google[0]["google_search_term"] == "ai jobs in Europe"
    assert {c["country_indeed"] for c in indeed} >= {"Spain", "Germany", "Poland"}
    assert jobs[-1].country is None  # Google's region-wide results: placed from their text


async def test_reed_runs_when_the_uk_is_in_the_list(monkeypatch):
    monkeypatch.setattr(reed.config, "get", lambda k: "k")
    assert await reed.fetch(SearchCriteria(query="x", countries=["es", "de"])) == []
