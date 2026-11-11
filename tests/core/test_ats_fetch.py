"""Reading one ad from an ATS API instead of scraping its browser-rendered page."""
import httpx
import pytest

from jobagent.core import fetch as fetch_mod
from jobagent.core.ats_fetch import fetch_posting, route
from jobagent.core.fetch import FetchError, fetch_ad

ASHBY_URL = "https://jobs.ashbyhq.com/Reka/9cdfc4f4-9594-49eb-9eaa-08aff01aa22f"
BODY = "We are an AI research lab building foundational intelligence for the physical world. " * 4

ASHBY_JSON = {"jobs": [
    {"id": "9cdfc4f4-9594-49eb-9eaa-08aff01aa22f",
     "title": "Member of Technical Staff (Robotics)", "location": "UK, Remote",
     "employmentType": "FullTime", "workplaceType": None,
     "compensation": {"compensationTierSummary": "£120K - £160K"},
     "descriptionPlain": BODY},
    {"id": "other-posting", "title": "Someone Else", "descriptionPlain": "not this one"},
]}


def _client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.mark.parametrize("url,org,posting_id", [
    (ASHBY_URL, "Reka", "9cdfc4f4-9594-49eb-9eaa-08aff01aa22f"),
    ("https://jobs.lever.co/acme/1a2b3c4d-5e6f-4a8b-9c0d-1e2f3a4b5c6d",
     "acme", "1a2b3c4d-5e6f-4a8b-9c0d-1e2f3a4b5c6d"),
    ("https://boards.greenhouse.io/acme/jobs/4567", "acme", "4567"),
    ("https://job-boards.greenhouse.io/acme/jobs/4567", "acme", "4567"),
    ("https://apply.workable.com/acme/j/ABC123DEF/", "acme", "ABC123DEF"),
    ("https://www.capgemini.com/jobs/100001-es_ES_DATA/Data-Platform-Lead",
     "capgemini", "100001-es_ES_DATA"),
])
def test_recognises_the_boards_that_render_in_the_browser(url, org, posting_id):
    routed = route(url)
    assert routed is not None, url
    assert routed[1] == org and routed[2] == posting_id


@pytest.mark.parametrize("url", [
    "https://www.linkedin.com/jobs/view/4407048892/",
    "https://example.com/careers/head-of-ai",
    "https://jobs.ashbyhq.com/Reka",  # a board, not one posting
])
def test_leaves_everything_else_to_the_html_fetcher(url):
    assert route(url) is None


async def test_reads_an_ashby_posting_by_its_id():
    def handler(request):
        assert request.url.path == "/posting-api/job-board/Reka"
        return httpx.Response(200, json=ASHBY_JSON)

    async with _client(handler) as client:
        text = await fetch_posting(client, ASHBY_URL)

    assert "Member of Technical Staff (Robotics)" in text
    assert "UK, Remote" in text
    assert "£120K - £160K" in text
    assert "foundational intelligence" in text
    assert "not this one" not in text  # the other posting on the same board
    # An absent workplaceType used to render the literal word "None" into the ad text.
    assert "None" not in text.splitlines()[2]


async def test_an_unknown_posting_id_falls_back_rather_than_guessing():
    def handler(request):
        return httpx.Response(200, json={"jobs": [{"id": "someone-else"}]})

    async with _client(handler) as client:
        assert await fetch_posting(client, ASHBY_URL) is None


@pytest.mark.parametrize("response", [
    httpx.Response(404),
    httpx.Response(500),
    httpx.Response(200, text="not json at all"),
    httpx.Response(200, json={"jobs": [{"id": "9cdfc4f4-9594-49eb-9eaa-08aff01aa22f",
                                        "descriptionPlain": "too short"}]}),
])
async def test_a_broken_api_falls_back_instead_of_failing(response):
    # A changed API or an unlisted posting is a reason to scrape the page, never a
    # reason to fail his submission.
    async with _client(lambda request: response) as client:
        assert await fetch_posting(client, ASHBY_URL) is None


async def test_fetch_ad_prefers_the_api_over_the_rendered_page(monkeypatch):
    async def fake_posting(client, url):
        return "the ad text from the API " * 20
    monkeypatch.setattr(fetch_mod, "fetch_posting", fake_posting)

    async def must_not_run(self, url, **kw):
        raise AssertionError("the page must not be fetched when the API answered")
    monkeypatch.setattr(httpx.AsyncClient, "get", must_not_run)

    assert "the ad text from the API" in await fetch_ad(ASHBY_URL)


async def test_fetch_ad_still_reports_a_javascript_page_it_cannot_read(monkeypatch):
    async def no_posting(client, url):
        return None
    monkeypatch.setattr(fetch_mod, "fetch_posting", no_posting)

    async def empty_shell(self, url, **kw):
        return httpx.Response(200, text="<html><body><div id='root'></div></body></html>")
    monkeypatch.setattr(httpx.AsyncClient, "get", empty_shell)

    with pytest.raises(FetchError) as e:
        await fetch_ad("https://example.com/some-spa-job")
    assert "paste the ad text instead" in str(e.value)


async def test_reads_a_capgemini_posting_from_its_job_api():
    # Capgemini's job pages are filled in by script: a plain GET saw 604 characters of
    # navigation, and the analyser called the job "Unspecified role".
    def handler(request):
        assert request.url.path == "/api/job-search/100001-es_ES_DATA"
        return httpx.Response(200, json={
            "title": "Data Platform Lead", "brand": "Capgemini Engineering",
            "location": "Madrid", "contract_type": "Permanente",
            "description": "<div><p>" + BODY + "</p><ul><li>Design agent architectures.</li></ul></div>"})

    async with _client(handler) as client:
        text = await fetch_posting(
            client, "https://www.capgemini.com/jobs/100001-es_ES_DATA/Data-Platform-Lead")
    assert text.startswith("Data Platform Lead")
    assert "Capgemini Engineering · Madrid · Permanente" in text
    assert "Design agent architectures." in text and "<" not in text
