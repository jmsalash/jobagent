import httpx
import pytest
from jobagent.ingest import adzuna
from jobagent.ingest.base import AdapterSkip, SearchCriteria

PAYLOAD = {"results": [{
    "title": "Head of AI", "company": {"display_name": "Acme"},
    "location": {"display_name": "London, UK"},
    "salary_min": 100000.0, "salary_max": 130000.0,
    "redirect_url": "https://adzuna/j/1", "description": "Lead the AI team",
    "contract_time": "full_time", "contract_type": "permanent"}]}


def _mock(payload, status=200):
    return httpx.MockTransport(lambda req: httpx.Response(status, json=payload))


async def test_fetch_maps_fields(monkeypatch):
    monkeypatch.setattr(adzuna.config, "get",
                        lambda k: {"ADZUNA_APP_ID": "i", "ADZUNA_APP_KEY": "k"}.get(k))
    monkeypatch.setattr(adzuna, "_client", lambda: httpx.AsyncClient(transport=_mock(PAYLOAD)))
    jobs = await adzuna.fetch(SearchCriteria(query="head of ai", country="gb"))
    j = jobs[0]
    assert j.company == "Acme" and j.salary_disclosed and j.salary_min == 100000
    assert j.salary_currency == "GBP" and j.employment_hint == "full_time"
    assert j.source == "adzuna" and j.country == "gb"


async def test_skip_without_credentials(monkeypatch):
    monkeypatch.setattr(adzuna.config, "get", lambda k: None)
    with pytest.raises(AdapterSkip):
        await adzuna.fetch(SearchCriteria(query="x"))


async def test_401_error_message_never_contains_credentials(monkeypatch):
    monkeypatch.setattr(adzuna.config, "get",
                        lambda k: {"ADZUNA_APP_ID": "supersecretid",
                                   "ADZUNA_APP_KEY": "supersecretkey"}.get(k))
    monkeypatch.setattr(adzuna, "_client", lambda: httpx.AsyncClient(transport=_mock({}, status=401)))
    with pytest.raises(RuntimeError) as exc_info:
        await adzuna.fetch(SearchCriteria(query="x", country="gb"))
    msg = str(exc_info.value)
    assert "supersecretid" not in msg
    assert "supersecretkey" not in msg
    assert "401" in msg
    # the original httpx error (which embeds the URL/credentials) is not chained in
    assert exc_info.value.__cause__ is None
