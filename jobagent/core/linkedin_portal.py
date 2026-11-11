"""LinkedIn's own job search, in jobagent's browser window, with a button on every job.

The candidate searches LinkedIn themselves; jobagent never searches, scrolls or opens
jobs on its own. It adds a "+ jobagent" button to each job card and to the job they have
open. Clicking it sends that one job to jobagent, which scores it like an ad they pasted.

- On the open job, the description is read from the page they are looking at.
- On a card in the list, the description is not on the page yet, so jobagent asks
  LinkedIn for that one job's posting: one request, because they clicked.

The window uses jobagent's saved browser profile, so they stay signed in to LinkedIn
between sessions unless they turn that off in Settings.
"""
import logging
import re

from bs4 import BeautifulSoup

from jobagent.core import apply_settings, browser

log = logging.getLogger("jobagent.linkedin")

JOBS_URL = "https://www.linkedin.com/jobs/"
VIEW = "https://www.linkedin.com/jobs/view/{}/"
GUEST = "https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{}"

# Set by the web app: async add(payload) -> dict, async known(ids) -> {id: {...}}.
HANDLERS: dict = {}

INJECT_JS = r"""
(() => {
  if (!/(^|\.)linkedin\.com$/.test(location.hostname) || window.__jobagent) return;
  window.__jobagent = true;
  const css = document.createElement('style');
  css.textContent = `.jobagent-add{margin:6px 0 2px;padding:3px 12px;border-radius:14px;border:1px solid #0a66c2;
    background:#fff;color:#0a66c2;font:600 13px -apple-system,system-ui,sans-serif;cursor:pointer;display:inline-block}
    .jobagent-add:hover{background:#eaf3fc}.jobagent-add[disabled]{cursor:default;border-color:#5b8f3a;color:#3d6b22;background:#f1f8ec}
    .jobagent-add.big{margin:10px 0;padding:6px 16px;font-size:14px}`;

  const status = new Map();          // LinkedIn job id -> label once known to jobagent
  const label = (id) => status.get(id) || '+ jobagent';
  const paint = (b) => { const s = status.get(b.dataset.id); b.textContent = label(b.dataset.id); b.disabled = !!s; };

  function button(id, big, payload) {
    const b = document.createElement('button');
    b.type = 'button'; b.className = 'jobagent-add' + (big ? ' big' : ''); b.dataset.id = id;
    b.title = 'Send this job to jobagent to be scored';
    paint(b);
    b.addEventListener('click', async (e) => {
      e.preventDefault(); e.stopPropagation();
      b.disabled = true; b.textContent = 'Adding…';
      try {
        const r = await window.jobagentAdd(payload());
        status.set(id, r && r.ok ? (r.existing ? 'In jobagent' : 'Added · scoring') : '');
        if (!(r && r.ok)) { b.disabled = false; b.textContent = (r && r.message) || 'Try again'; return; }
      } catch (err) { b.disabled = false; b.textContent = 'Try again'; return; }
      document.querySelectorAll(`.jobagent-add[data-id="${id}"]`).forEach(paint);
    });
    return b;
  }

  // "/jobs/view/4012345678/" signed in; "/jobs/view/ai-engineer-at-acme-4012345678" on public pages.
  const idFromHref = (h) => ((h || '').match(/\/jobs\/view\/(?:[^/?#]*?-)?(\d{6,})/) || [])[1];
  const openId = () => new URL(location.href).searchParams.get('currentJobId') || idFromHref(location.pathname);

  // The description of the job open on the right. Older layout: named containers. Newer
  // layout (random class names): LinkedIn's expandable text box, or the block that
  // starts with the "About the job" heading.
  function openDescription() {
    for (const sel of ['#job-details', '.jobs-description__content', '.jobs-box__html-content', '[data-testid="expandable-text-box"]']) {
      const e = document.querySelector(sel); const t = (e?.innerText || '').trim();
      if (t.length > 200) return t;
    }
    const h = [...document.querySelectorAll('h2, h3')].find((x) => /^\s*About the job\s*$/i.test(x.innerText || ''));
    let e = h; while (e && (e.innerText || '').length < 300) e = e.parentElement;
    return (e?.innerText || '').trim();
  }

  async function scan() {
    const fresh = [];
    // One button per job in the list, one under the open job: never two for the same card.
    const add = (id, host, big, payload, where = 'append') => {
      if (!id || !host) return;
      if (document.querySelector(`.jobagent-add${big ? '.big' : ':not(.big)'}[data-id="${id}"]`)) return;
      const b = button(id, big, payload);
      if (where === 'after') host.insertAdjacentElement('afterend', b); else host.appendChild(b);
      fresh.push(id);
    };
    // Cards in the results list. Newer layout: a div per card, marked with the job id.
    for (const card of document.querySelectorAll('[componentkey^="job-card-component-ref-"]')) {
      // The marker sits on nested elements of the same card: use the outermost, so the
      // button goes under the whole card rather than beside its inner row.
      if (card.parentElement?.closest('[componentkey^="job-card-component-ref-"]')) continue;
      const id = (card.getAttribute('componentkey').match(/(\d{6,})/) || [])[1];
      add(id, card, false, () => ({ id, card: card.innerText.slice(0, 800) }));
    }
    // Older layout and the public pages: list items holding a link to the job.
    for (const a of document.querySelectorAll('a[href*="/jobs/view/"]')) {
      const id = idFromHref(a.getAttribute('href'));
      const card = a.closest('li');
      if (!card || card.querySelector('.jobagent-add')) continue;
      add(id, card, false, () => ({ id, card: card.innerText.slice(0, 800) }));
    }
    // The job open on the right: a big button under its title.
    const id = openId();
    if (id && !document.querySelector(`.jobagent-add.big[data-id="${id}"]`)) {
      const titleLink = [...document.querySelectorAll(`a[href*="/jobs/view/${id}"]`)].find((a) => !a.closest('li, [componentkey^="job-card-component-ref-"]'));
      const title = titleLink || document.querySelector('.job-details-jobs-unified-top-card__job-title, .jobs-unified-top-card__job-title');
      if (title) {
        document.querySelectorAll('.jobagent-add.big').forEach((b) => b.remove());
        const host = title.closest('h1, h2, div') || title;
        const top = () => (host.parentElement?.innerText || host.innerText || '').slice(0, 1500);
        add(id, host, true, () => ({ id, card: top(), description: openDescription() }), 'after');
      }
    }
    const unknown = fresh.filter((x) => !status.has(x));
    if (unknown.length && window.jobagentKnown) {
      try {
        const known = await window.jobagentKnown([...new Set(unknown)]);
        for (const [k, v] of Object.entries(known || {})) status.set(k, v);
        document.querySelectorAll('.jobagent-add').forEach(paint);
      } catch (e) { /* jobagent not answering: buttons stay as they are */ }
    }
  }
  // Init scripts run before the page has any elements: start once it does.
  function start() {
    (document.head || document.documentElement).appendChild(css);
    let queued = false;
    new MutationObserver(() => { if (!queued) { queued = true; setTimeout(() => { queued = false; scan(); }, 600); } })
      .observe(document.documentElement, { childList: true, subtree: true });
    scan();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start, { once: true });
  else start();
})();
"""


def job_id(value: str) -> str:
    m = re.search(r"(\d{6,})", str(value or ""))
    return m.group(1) if m else ""


def _posting_text(html: str) -> str:
    soup = BeautifulSoup(html or "", "html.parser")
    node = soup.select_one(".show-more-less-html__markup") or soup.select_one(".description__text")
    return node.get_text("\n", strip=True) if node else ""


async def posting(ctx, lid: str) -> str:
    """One job's description, asked for once because they clicked its button."""
    try:
        resp = await ctx.request.get(GUEST.format(lid), timeout=20000)
        return _posting_text(await resp.text()) if resp.ok else ""
    except Exception:  # noqa: BLE001
        return ""


async def _setup(ctx) -> None:
    """Runs each time jobagent's window opens: the buttons on LinkedIn pages, the bridge
    back to jobagent, and their choice about staying signed in."""
    if not apply_settings.load().get("linkedin_stay_signed_in", True):
        await ctx.clear_cookies(domain=re.compile(r"linkedin\.com$"))

    async def add(source, payload):
        handler = HANDLERS.get("add")
        log.info("linkedin add: %s", {k: (v[:60] if isinstance(v, str) else v) for k, v in (payload or {}).items()})
        if handler is None or not isinstance(payload, dict):
            return {"ok": False, "message": "jobagent is not ready"}
        try:
            result = await handler(ctx, payload)
        except Exception as e:  # noqa: BLE001 - the button says so instead of hanging
            log.exception("linkedin add failed")
            return {"ok": False, "message": f"Failed: {str(e)[:80]}"}
        log.info("linkedin add -> %s", result)
        return result

    async def known(source, ids):
        handler = HANDLERS.get("known")
        try:
            return await handler([str(i) for i in ids or []]) if handler else {}
        except Exception:  # noqa: BLE001
            log.exception("linkedin known failed")
            return {}

    await ctx.expose_binding("jobagentAdd", add)
    await ctx.expose_binding("jobagentKnown", known)
    await ctx.add_init_script(INJECT_JS)


browser.SETUP.append(_setup)


async def open_search(url: str = "") -> None:
    """Bring up LinkedIn's job search in jobagent's window: the open LinkedIn tab if
    there is one, otherwise a new one. Signing in, if needed, happens right there."""
    ctx = await browser.shared_context()
    for page in ctx.pages:
        if "linkedin.com" in (page.url or ""):
            await page.bring_to_front()
            return
    blank = [p for p in ctx.pages if (p.url or "about:blank") == "about:blank"]
    page = blank[0] if blank else await ctx.new_page()
    target = url if re.match(r"https://(www\.)?linkedin\.com/jobs/", url or "") else JOBS_URL
    await page.goto(target, wait_until="domcontentloaded", timeout=45000)
    await page.bring_to_front()


async def state() -> list[dict]:
    """What the LinkedIn tabs look like from inside: for diagnosing the buttons."""
    ctx = browser._shared["ctx"]
    out = []
    for page in (ctx.pages if ctx else []):
        if "linkedin.com" not in (page.url or ""):
            continue
        try:
            info = await page.evaluate("""() => ({ injected: !!window.__jobagent, bridge: typeof window.jobagentAdd,
              buttons: document.querySelectorAll('.jobagent-add').length,
              labels: [...document.querySelectorAll('.jobagent-add')].slice(0, 5).map(b => b.textContent),
              links: document.querySelectorAll('a[href*="/jobs/view/"]').length,
              cards: document.querySelectorAll('[componentkey^="job-card-component-ref-"], [data-job-id], [data-occludable-job-id]').length })""")
        except Exception as e:  # noqa: BLE001
            info = {"error": str(e)[:200]}
        out.append({"url": page.url[:150], **info})
    return out
