import sys
import types

import httpx
import pytest
from jobagent.ingest import adecco, jobspy_adapter
from jobagent.ingest.base import AdapterSkip, SearchCriteria


async def test_jobspy_skips_when_lib_missing(monkeypatch):
    monkeypatch.setattr(jobspy_adapter, "_import_jobspy", lambda: None)
    with pytest.raises(AdapterSkip):
        await jobspy_adapter.fetch(SearchCriteria(query="x"))


async def test_jobspy_maps_dataframe_rows(monkeypatch):
    rows = [{"site": "indeed", "title": "Head of AI", "company": "Acme",
             "location": "Madrid, Spain", "job_url": "https://indeed/1",
             "description": "lead ai", "min_amount": 80000.0, "max_amount": 100000.0,
             "currency": "EUR", "is_remote": True, "job_type": "fulltime"}]

    class FakeDF:
        def to_dict(self, orient):
            assert orient == "records"
            return rows

    fake_mod = types.SimpleNamespace(scrape_jobs=lambda **kw: FakeDF())
    monkeypatch.setattr(jobspy_adapter, "_import_jobspy", lambda: fake_mod)
    jobs = await jobspy_adapter.fetch(SearchCriteria(query="head of ai", country="es"))
    j = jobs[0]
    assert j.company == "Acme" and j.salary_disclosed and j.remote_hint == "remote"
    assert j.employment_hint == "full_time" and j.source == "jobspy"


ADECCO_HTML = """<html><body>
<a class="offer-title" href="/oferta/1">AI Engineer</a>
<span class="offer-company">TechCo</span>
<span class="offer-location">Madrid</span>
<a class="offer-title" href="/oferta/2">Data Analyst</a>
<span class="offer-company">DataCo</span>
<span class="offer-location">Barcelona</span>
</body></html>"""


async def test_adecco_parses_cards(monkeypatch):
    monkeypatch.setattr(adecco, "_client", lambda: httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, text=ADECCO_HTML))))
    jobs = await adecco.fetch(SearchCriteria(query="ai engineer", country="es"))
    assert jobs and jobs[0].company == "TechCo" and jobs[0].apply_url.startswith("https://www.adecco.es")


async def test_adecco_unrecognized_markup_returns_empty(monkeypatch):
    monkeypatch.setattr(adecco, "_client", lambda: httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, text="<html>redesigned</html>"))))
    assert await adecco.fetch(SearchCriteria(query="ai", country="es")) == []
