import httpx
import pytest
from jobagent.core.fetch import FetchError, fetch_ad


def _transport(html: str, status: int = 200):
    return httpx.MockTransport(lambda req: httpx.Response(status, text=html))


async def test_fetch_extracts_text(monkeypatch):
    html = "<html><body><nav>menu</nav><main><h1>Head of AI</h1><p>" + "Great role. " * 40 + "</p></main><script>x()</script></body></html>"
    monkeypatch.setattr("jobagent.core.fetch._client", lambda: httpx.AsyncClient(transport=_transport(html)))
    text = await fetch_ad("https://example.com/job")
    assert "Head of AI" in text and "x()" not in text and "menu" not in text


async def test_fetch_rejects_thin_pages(monkeypatch):
    monkeypatch.setattr("jobagent.core.fetch._client", lambda: httpx.AsyncClient(transport=_transport("<html><body>JS required</body></html>")))
    with pytest.raises(FetchError, match="paste"):
        await fetch_ad("https://example.com/job")


async def test_fetch_rejects_error_status(monkeypatch):
    monkeypatch.setattr("jobagent.core.fetch._client", lambda: httpx.AsyncClient(transport=_transport("nope", 403)))
    with pytest.raises(FetchError):
        await fetch_ad("https://example.com/job")


async def test_fetch_handles_network_error(monkeypatch):
    def handler(req):
        raise httpx.ConnectError("boom", request=req)
    transport = httpx.MockTransport(handler)
    monkeypatch.setattr("jobagent.core.fetch._client", lambda: httpx.AsyncClient(transport=transport))
    with pytest.raises(FetchError, match="paste"):
        await fetch_ad("https://example.com/job")


async def test_fetch_collapses_multiple_newlines(monkeypatch):
    html = "<html><body><p>Paragraph 1. " + "Content. " * 30 + "</p><br><br><br><p>Paragraph 2. " + "Content. " * 30 + "</p></body></html>"
    monkeypatch.setattr("jobagent.core.fetch._client", lambda: httpx.AsyncClient(transport=_transport(html)))
    text = await fetch_ad("https://example.com/job")
    assert "\n\n\n" not in text and "Paragraph 1" in text and "Paragraph 2" in text


async def test_a_site_that_never_answers_is_read_in_a_browser(monkeypatch):
    from jobagent.core import browser

    def handler(req):
        raise httpx.ReadTimeout("", request=req)
    monkeypatch.setattr("jobagent.core.fetch._client",
                        lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(browser, "available", lambda: True)

    async def rendered(url):
        return "<html><body><h1>Associate, Tech & AI</h1><p>" + "Client work. " * 40 + "</p></body></html>"
    monkeypatch.setattr(browser, "page_html", rendered)
    assert "Associate, Tech & AI" in await fetch_ad("https://careers.example-firm.com/x")


async def test_a_block_page_in_the_browser_still_asks_for_the_text(monkeypatch):
    from jobagent.core import browser
    monkeypatch.setattr("jobagent.core.fetch._client",
                        lambda: httpx.AsyncClient(transport=_transport("nope", 403)))
    monkeypatch.setattr(browser, "available", lambda: True)

    async def denied(url):
        return "<html><body><h1>Access Denied</h1><p>" + "Reference number. " * 15 + "</p></body></html>"
    monkeypatch.setattr(browser, "page_html", denied)
    with pytest.raises(FetchError, match="browser could not read it either"):
        await fetch_ad("https://example.com/job")
