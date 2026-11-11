"""A real browser, for what a plain HTTP request cannot do.

Some careers sites (those behind a bot shield) never answer anything that is not a
browser, and application forms need one by definition. This drives the user's own Google
Chrome through Playwright, or Playwright's Chromium when Chrome is not installed.

The browser keeps its own profile in the data folder, separate from the user's everyday
Chrome profile: sign-ins they make there (a Workday account, say) are remembered for the
next time, and nothing from their own browsing is visible to it.

Optional: needs `pip install -e '.[browser]'`. Without it, `available()` is False and
callers fall back to asking for the ad text.
"""
import asyncio
import logging

from jobagent import paths

log = logging.getLogger("jobagent.browser")

# One window on the saved profile, shared: Chrome will not open a profile twice, so the
# LinkedIn tab and a form being filled are tabs of the same window rather than rivals.
_shared: dict = {"pw": None, "ctx": None}
_lock = asyncio.Lock()
# Run on the shared window each time it opens: init scripts, bindings, cookie rules.
SETUP: list = []

SETTLE_MS = 2500       # after load: let a JS-rendered ad fill in
NAV_TIMEOUT_MS = 45000


def available() -> bool:
    try:
        import playwright.async_api  # noqa: F401
    except ImportError:
        return False
    return True


def profile_dir():
    d = paths.data_dir() / "browser-profile"
    d.mkdir(parents=True, exist_ok=True)
    return d


async def open_context(pw, headless: bool, sized_by_window: bool = False):
    """The persistent profile in Chrome if it is installed, otherwise in Chromium. A
    window they use themselves follows its own size instead of a fixed viewport."""
    size = {"no_viewport": True} if sized_by_window else {"viewport": {"width": 1280, "height": 900}}
    kwargs = dict(user_data_dir=str(profile_dir()), headless=headless, **size,
                  args=["--disable-blink-features=AutomationControlled"])
    try:
        return await pw.chromium.launch_persistent_context(channel="chrome", **kwargs)
    except Exception as e:  # noqa: BLE001 - no Chrome installed: use Playwright's own
        log.info("Chrome not available (%s); using Chromium", e)
        return await pw.chromium.launch_persistent_context(**kwargs)


async def shared_context():
    """The shared, visible window on the saved profile, opened on first use."""
    async with _lock:
        if _shared["ctx"] is None:
            from playwright.async_api import async_playwright
            pw = await async_playwright().start()
            try:
                ctx = await open_context(pw, headless=False, sized_by_window=True)
            except Exception:
                await pw.stop()
                raise
            ctx.on("close", lambda *_: _forget(pw))
            _shared.update(pw=pw, ctx=ctx)
            for hook in SETUP:
                try:
                    await hook(ctx)
                except Exception as e:  # noqa: BLE001 - a hook must not keep the window shut
                    log.warning("browser setup hook failed: %s", e)
        return _shared["ctx"]


def _forget(pw) -> None:
    """They closed the window: the next use opens a fresh one."""
    _shared.update(pw=None, ctx=None)
    try:
        asyncio.get_running_loop().create_task(pw.stop())
    except RuntimeError:
        pass


def shared_open() -> bool:
    return _shared["ctx"] is not None


async def close_shared() -> None:
    ctx = _shared["ctx"]
    if ctx is not None:
        try:
            await ctx.close()
        except Exception:  # noqa: BLE001 - already closed by them
            _shared.update(pw=None, ctx=None)


async def _read(url: str, headless: bool) -> str:
    """One page in a throwaway browser: reading an ad needs no sign-in, and the saved
    profile may be busy with a form being filled at the same time."""
    from playwright.async_api import async_playwright
    async with async_playwright() as pw:
        args = ["--disable-blink-features=AutomationControlled"]
        try:
            b = await pw.chromium.launch(channel="chrome", headless=headless, args=args)
        except Exception:  # noqa: BLE001 - no Chrome installed
            b = await pw.chromium.launch(headless=headless, args=args)
        try:
            page = await b.new_page(viewport={"width": 1280, "height": 900})
            resp = await page.goto(url, wait_until="domcontentloaded", timeout=NAV_TIMEOUT_MS)
            if resp is not None and resp.status >= 400:
                return ""
            try:
                await page.wait_for_load_state("networkidle", timeout=10000)
            except Exception:  # noqa: BLE001 - pages that poll forever never go idle
                pass
            await page.wait_for_timeout(SETTLE_MS)
            return await page.content()
        finally:
            await b.close()


async def page_html(url: str) -> str:
    """The page as a browser renders it. Tries without a window first; bot shields that
    turn away headless browsers get a visible one, which closes when the page is read.
    Returns "" when neither gets the page."""
    for headless in (True, False):
        try:
            html = await _read(url, headless)
        except Exception as e:  # noqa: BLE001 - a failed attempt falls through
            log.info("browser read failed (headless=%s): %s", headless, e)
            html = ""
        if html and len(html) > 2000:
            return html
    return ""
