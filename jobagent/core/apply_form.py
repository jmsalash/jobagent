"""Fill in an application form in a real browser.

The agent gets a handful of browser tools defined here rather than a general-purpose
browser, so the rules that matter are enforced in code, whatever the model decides.
What it may do on its own is set by the candidate in their applying settings
(`apply_settings`); without them it does nothing on their behalf:

- passwords: the model never sees or types one. `fill_password` makes the code type the
  site's password from the keychain; creating an account needs "register for me";
- equality and disability questions: only ever "prefer not to say", and only when they
  chose that; salary only when they gave their expectation; consent and terms boxes only
  when they let it register or submit for them;
- Submit and Send: only through `submit`, only with "submit for me" on. Apply is allowed
  as the entry button on the ad, before anything is filled;
- LinkedIn Easy Apply: never. Those are theirs to click through.

The browser stays open when the agent stops, so the candidate can sign in, verify an
account, answer what was left for them, check everything, and press Submit themselves.
"""
import asyncio
import json
import logging
import re
import time
from pathlib import Path

from jobagent import db
from jobagent.core import apply_settings, browser, llm
from jobagent.core.career import load_career
from jobagent.cv.docx_edit import DocxPackage

log = logging.getLogger("jobagent.apply_form")

REPORT_FILE = "fill-report.json"
MAX_TURNS = 250
SNAPSHOT_ITEMS = 300
SNAPSHOT_TEXT = 3000

# Clicked only before any field is filled (the button on the ad that opens the form).
ENTRY_ONLY = re.compile(r"\b(apply|aplicar|solicitar|postular|inscribirse|candidatar)", re.I)
# Never clicked: these send the application.
SENDS = re.compile(r"\b(submit|send|enviar|finali[sz]ar|finish|presentar|confirm(ar)? (y )?(apply|aplicar)"
                   r"|complete (my )?application|send application)\b", re.I)
# Questions that are the candidate's unless their settings say how to answer them.
EQUALITY = re.compile(
    r"disab|discapacidad|minusval|gender|g[eé]nero|\bsex\b|\bsexo\b|sexual|orientaci[oó]n"
    r"|ethnic|etnia|\brace\b|racial|veteran|religi|pregnan|embaraz|pronoun", re.I)
SALARY = re.compile(r"salary|salario|retribuci|remuneraci|compensation|pay expectation"
                    r"|desired pay|expected pay", re.I)
CONSENT = re.compile(r"\bagree\b|consent|consiento|acepto|terms and|t[eé]rminos|privacy"
                     r"|privacidad|pol[ií]tica de", re.I)
PASSWORD = re.compile(r"password|contrase[nñ]a|passwort|mot de passe", re.I)
PREFER_NOT = re.compile(r"prefer not|rather not|decline|not to (say|answer|disclose)|no (deseo|quiero)"
                        r"|prefiero no|no contestar|no responder|no especificar", re.I)
EASY_APPLY = re.compile(r"easy apply|solicitud sencilla", re.I)
BANNER_JS = r"""
({ text, tone }) => {
  let host = document.getElementById('jobagent-banner');
  if (!host) {
    host = document.createElement('div');
    host.id = 'jobagent-banner';
    host.style.cssText = 'position:fixed;left:12px;bottom:12px;z-index:2147483647;pointer-events:none;max-width:min(560px,90vw)';
    host.attachShadow({ mode: 'open' }).innerHTML =
      '<div id="b" style="font:600 13px -apple-system,system-ui,sans-serif;padding:8px 12px;border-radius:8px;' +
      'box-shadow:0 2px 10px rgba(0,0,0,.25);line-height:1.35"></div>';
    (document.body || document.documentElement).appendChild(host);
  }
  const b = host.shadowRoot.getElementById('b');
  const colours = { work: ['#0f2a44', '#e8f1fb'], wait: ['#5a3d00', '#fff4d6'], bad: ['#5c1a14', '#fde8e6'], ok: ['#1d4d2b', '#e6f6ea'] };
  const [fg, bg] = colours[tone] || colours.work;
  b.style.color = fg; b.style.background = bg; b.style.border = '1px solid ' + fg;
  b.textContent = 'jobagent: ' + text;
}
"""

COOKIES_ALL = re.compile(r"(accept|allow|aceptar|permitir)( all| todas?)?( las)? cookies", re.I)

SNAPSHOT_JS = r"""
(start) => {
  for (const el of document.querySelectorAll('[data-ja]')) el.removeAttribute('data-ja');
  const out = []; let n = start;
  const vis = (el) => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return (r.width > 0 || r.height > 0) && s.visibility !== 'hidden' && s.display !== 'none'; };
  const clean = (t) => (t || '').replace(/\s+/g, ' ').trim().slice(0, 160);
  const labelOf = (el) => {
    let t = el.getAttribute('aria-label') || '';
    const lb = el.getAttribute('aria-labelledby');
    if (!t && lb) t = lb.split(/\s+/).map((id) => document.getElementById(id)?.innerText || '').join(' ');
    if (!t && el.id) { const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`); if (l) t = l.innerText; }
    if (!t) { const l = el.closest('label'); if (l) t = l.innerText; }
    if (!t) t = el.getAttribute('placeholder') || el.getAttribute('title') || '';
    if (!t && (el.tagName === 'BUTTON' || el.tagName === 'A' || el.getAttribute('role'))) t = el.innerText || el.value;
    if (!t) t = el.getAttribute('name') || '';
    return clean(t);
  };
  const SEL = 'input:not([type=hidden]),select,textarea,button,a[href],[role=button],[role=combobox],' +
              '[role=checkbox],[role=radio],[role=option],[role=listbox],[role=menuitem],[role=tab],' +
              '[role=switch],[role=textbox],[contenteditable=true]';
  for (const el of document.querySelectorAll(SEL)) {
    if (!vis(el) && el.type !== 'file') continue;
    n++; el.setAttribute('data-ja', String(n));
    const o = { ref: n, tag: el.tagName.toLowerCase(), role: el.getAttribute('role') || '',
                type: el.tagName === 'INPUT' ? (el.type || 'text') : '', label: labelOf(el),
                group: clean(el.closest('fieldset')?.querySelector('legend')?.innerText ||
                             el.closest('[role=radiogroup],[role=group]')?.getAttribute('aria-label') || '') };
    if (el.required || el.getAttribute('aria-required') === 'true') o.required = true;
    if (el.disabled || el.getAttribute('aria-disabled') === 'true') o.disabled = true;
    if (el.getAttribute('aria-invalid') === 'true') o.invalid = true;
    if ((el.tagName === 'INPUT' && !['checkbox', 'radio', 'file', 'button', 'submit'].includes(el.type))
        || el.tagName === 'TEXTAREA') o.value = el.type === 'password' ? '' : (el.value || '').slice(0, 120);
    if (el.type === 'checkbox' || el.type === 'radio') o.checked = el.checked;
    if (el.getAttribute('aria-checked')) o.checked = el.getAttribute('aria-checked') === 'true';
    if (el.tagName === 'SELECT') { o.value = el.selectedOptions[0]?.text?.trim() || '';
      o.options = [...el.options].slice(0, 40).map((x) => x.text.trim()); }
    if (el.type === 'file') o.files = [...(el.files || [])].map((f) => f.name);
    out.push(o);
  }
  const text = (document.body?.innerText || '').replace(/\n\s*\n+/g, '\n');
  // Only a CAPTCHA they can see: many sites (LinkedIn among them) load an invisible one.
  const shown = (el) => { const r = el.getBoundingClientRect(); const st = getComputedStyle(el);
    return r.width >= 30 && r.height >= 30 && st.visibility !== 'hidden' && st.display !== 'none' && st.opacity !== '0'; };
  const captcha = [...document.querySelectorAll('iframe[src*="recaptcha/api2/anchor"], iframe[src*="recaptcha/enterprise/anchor"], iframe[src*="hcaptcha"], iframe[src*="turnstile"], .h-captcha iframe, .cf-turnstile iframe')].some(shown)
    || /i'?m not a robot|no soy un robot|je ne suis pas un robot|ich bin kein roboter/i.test(text);
  return { items: out, text, next: n, captcha };
}
"""


def _line(o: dict) -> str:
    kind = o["role"] or (f"{o['tag']} {o['type']}".strip() if o["tag"] == "input" else o["tag"])
    bits = [f"[{o['ref']}] {kind}", json.dumps(o["label"], ensure_ascii=False)]
    if o.get("group"):
        bits.append(f"in {json.dumps(o['group'], ensure_ascii=False)}")
    if "value" in o:
        bits.append(f"= {json.dumps(o['value'], ensure_ascii=False)}")
    if "checked" in o:
        bits.append("(checked)" if o["checked"] else "(unchecked)")
    if o.get("options"):
        bits.append("options: " + " | ".join(o["options"]))
    if o.get("files"):
        bits.append("files: " + ", ".join(o["files"]))
    for flag in ("required", "invalid", "disabled"):
        if o.get(flag):
            bits.append(flag)
    return " ".join(bits)


def sensitive(item: dict) -> str | None:
    """What kind of question this element belongs to, if it is a guarded one."""
    words = f"{item.get('label', '')} {item.get('group', '')}"
    if item.get("type") == "password" or PASSWORD.search(words):
        return "password"
    if EQUALITY.search(words):
        return "equality"
    if SALARY.search(words):
        return "salary"
    if CONSENT.search(words):
        return "consent"
    return None


def allowed(kind: str | None, settings: dict, answer: str = "") -> bool:
    """May the agent answer a guarded question with `answer` (the option it picks, or the
    radio or checkbox label it clicks)?"""
    if kind is None:
        return True
    if kind == "equality":
        return settings.get("decline_equality", False) and bool(PREFER_NOT.search(answer))
    if kind == "salary":
        return bool(settings.get("salary"))
    if kind == "consent":
        return bool(settings.get("register") or settings.get("submit"))
    return False                                   # passwords: fill_password only


def is_theirs(item: dict, settings: dict | None = None) -> bool:
    """Shown to the agent as the candidate's to answer: guarded, and not answerable at all
    under their settings (equality questions stay answerable by "prefer not to say")."""
    kind = sensitive(item)
    if kind is None:
        return False
    s = settings or {}
    if kind == "equality":
        return not s.get("decline_equality")
    if kind == "password":
        return True
    return not allowed(kind, s)


class FormFiller:
    """One open browser, one application. Kept between agent runs, so "carry on" after the
    candidate signs in resumes on the same page."""

    def __init__(self, app_id: int, start_url: str, files: dict[str, Path]):
        self.app_id = app_id
        self.start_url = start_url
        self.files = files            # "cv" / "letter" -> PDF on disk
        self.ctx = self.page = None
        self.pages: list = []
        self.items: dict[int, dict] = {}
        self.frames: dict[int, object] = {}
        self.filled = 0
        self.state = "idle"           # running | needs_you | done | failed | stopped
        self.message = ""
        self.log: list[str] = []
        self.left: list[str] = []
        self.summary = ""
        self.task: asyncio.Task | None = None
        self.settings = apply_settings.load()
        self.need = ""                # what they must do: sign_in | verify | easy_apply | other
        self.submitted = False
        self.now = ""                  # what it is doing at this moment, in plain words
        self.problems: list[str] = []  # what went wrong, in plain words
        self.asked: set[str] = set()   # sites where they were asked to sign in
        self.captcha = False

    # ---- browser ---------------------------------------------------------------
    async def open(self) -> None:
        """A new tab in jobagent's browser window, shared with LinkedIn and anything else
        open there."""
        ctx = await browser.shared_context()
        self.ctx = ctx
        blank = [p for p in ctx.pages if (p.url or "about:blank") == "about:blank"]
        self.page = blank[0] if blank else await ctx.new_page()
        self.pages = [self.page]
        self._watch(self.page)
        # Bot shields stall a request now and then; a second try usually goes through. If
        # neither does, the tab is still open: the agent's first look shows what loaded,
        # and it can retry or ask the candidate.
        for _attempt in range(2):
            try:
                await self.page.goto(self.start_url, wait_until="domcontentloaded", timeout=30000)
                return
            except Exception as e:  # noqa: BLE001
                self.log.append(f"opening the ad failed ({str(e).splitlines()[0][:120]})")
                await asyncio.sleep(3)

    def _watch(self, page) -> None:
        # Many "Apply" buttons open the form in a new tab; follow it. Only tabs this one
        # opens: the LinkedIn tab, or anything else they have open, is never taken over.
        page.on("popup", self._follow)
        page.on("close", lambda *_: self._closed(page))

    def _follow(self, page) -> None:
        self.pages.append(page)
        self.page = page
        self._watch(page)

    def _closed(self, page) -> None:
        if page in self.pages:
            self.pages.remove(page)
        if self.page is page:
            self.page = self.pages[-1] if self.pages else None

    async def close(self) -> None:
        if self.task and not self.task.done():
            self.task.cancel()
        for page in list(self.pages) + ([self.page] if self.page and self.page not in self.pages else []):
            try:
                await page.close()
            except Exception:  # noqa: BLE001 - already closed
                pass
        self.pages, self.page, self.ctx = [], None, None
        # The window goes when nothing else is open in it.
        ctx = browser._shared["ctx"]
        if ctx is not None and not ctx.pages:
            await browser.close_shared()

    @property
    def is_open(self) -> bool:
        return self.page is not None and not self.page.is_closed()

    async def snapshot(self) -> str:
        page = self.page
        try:
            await page.wait_for_load_state("domcontentloaded", timeout=10000)
        except Exception:  # noqa: BLE001
            pass
        self.items, self.frames = {}, {}
        self.captcha = False
        n, lines, text = 0, [], ""
        for frame in page.frames:
            try:
                res = await frame.evaluate(SNAPSHOT_JS, n)
            except Exception:  # noqa: BLE001 - a cross-origin or detached frame
                continue
            for o in res["items"]:
                self.items[o["ref"]] = o
                self.frames[o["ref"]] = frame
            if frame == page.main_frame:
                text = res["text"]
            if frame == page.main_frame and res.get("captcha"):
                self.captcha = True
            n = res["next"]
        shown = list(self.items.values())[:SNAPSHOT_ITEMS]
        for o in shown:
            line = _line(o)
            kind = sensitive(o)
            if kind == "password":
                line += "  [password: use fill_password]"
            elif is_theirs(o, self.settings):
                line += "  [candidate answers this]"
            elif kind == "equality":
                line += "  [only 'prefer not to say']"
            lines.append(line)
        more = f"\n({len(self.items) - len(shown)} more elements not shown)" if len(self.items) > len(shown) else ""
        if self.captcha:
            more += ("\n\nTHIS PAGE HAS A CAPTCHA ('I'm not a robot'). Never try it: call ask_you "
                     "with kind other and ask the candidate to complete it in the window.")
        return (f"URL: {page.url}\nTitle: {await page.title()}\n\nPage text:\n{text[:SNAPSHOT_TEXT]}"
                f"\n\nElements:\n" + "\n".join(lines) + more)

    def name_of(self, ref) -> str:
        """An element as they would call it: its label, or what kind of thing it is."""
        item = self.items.get(int(ref)) if str(ref).lstrip("-").isdigit() else None
        if not item:
            return "an element"
        label = (item.get("label") or "").strip()
        kind = item.get("role") or item.get("type") or item.get("tag") or "element"
        return f'"{label[:60]}"' if label else f"a {kind}"

    async def banner(self, text: str, tone: str = "work") -> None:
        """A small bar in the page itself saying what jobagent is doing, so whoever is
        watching the window knows. Inside a shadow root, so the page's text (which the
        agent reads) never includes it, and it never takes a click."""
        self.now = text
        if self.page is None or self.page.is_closed():
            return
        try:
            await self.page.evaluate(BANNER_JS, {"text": text, "tone": tone})
        except Exception:  # noqa: BLE001 - a page mid-navigation: the next update shows
            pass

    def _loc(self, ref: int):
        if ref not in self.items:
            raise ToolRefusal(f"no element [{ref}] in the last look; call look again")
        return self.frames[ref].locator(f'[data-ja="{ref}"]').first

    async def _settle(self) -> None:
        await self.page.wait_for_timeout(700)

    # ---- actions (each returns a short result for the agent) --------------------
    def _guard_text(self, ref: int) -> dict:
        item = self.items.get(ref) or {}
        kind = sensitive(item)
        if kind == "password":
            raise ToolRefusal(f"[{ref}] is a password field; use fill_password")
        if kind == "equality" or not allowed(kind, self.settings):
            raise ToolRefusal(f"[{ref}] {item.get('label')!r} is the candidate's to answer; list it in finish")
        return item

    async def fill(self, ref: int, text: str) -> str:
        self._guard_text(ref)
        loc = self._loc(ref)
        try:
            await loc.fill(text, timeout=8000)
        except Exception:  # noqa: BLE001 - widgets that ignore fill(): type it instead
            await loc.click(timeout=8000)
            await self.page.keyboard.press("ControlOrMeta+A")
            await self.page.keyboard.type(text, delay=30)
        self.filled += 1
        await self._settle()
        return f"filled [{ref}]"

    async def type_keys(self, ref: int, text: str) -> str:
        self._guard_text(ref)
        await self._loc(ref).click(timeout=8000)
        await self.page.keyboard.type(text, delay=60)
        self.filled += 1
        await self._settle()
        return f"typed into [{ref}]"

    async def press(self, key: str) -> str:
        if key.lower() in ("enter", "return") and self.filled:
            # Enter in a filled form can send it.
            raise ToolRefusal("Enter can submit a filled form; click the field's own control instead")
        await self.page.keyboard.press(key)
        await self._settle()
        return f"pressed {key}"

    async def choose(self, ref: int, option: str) -> str:
        item = self.items.get(ref) or {}
        kind = sensitive(item)
        if kind == "password" or not allowed(kind, self.settings, option):
            raise ToolRefusal(f"[{ref}] {item.get('label')!r} is the candidate's to answer"
                              + (" (only a 'prefer not to say' option)" if kind == "equality"
                                 and self.settings.get("decline_equality") else ""))
        loc = self._loc(ref)
        if item.get("tag") == "select":
            opts = await loc.evaluate("el => [...el.options].map(o => o.text.trim())")
            match = next((o for o in opts if o.lower() == option.lower()), None) \
                or next((o for o in opts if option.lower() in o.lower()), None)
            if not match:
                near = [o for o in opts if option.split()[0].lower()[:4] in o.lower()][:15] or opts[:40]
                return f"no option like {option!r}; closest: {' | '.join(near)}"
            await loc.select_option(label=match, timeout=8000)
            self.filled += 1
            return f"chose {match!r}"
        # A custom dropdown: open it, type to filter where it takes typing, pick the match.
        await loc.click(timeout=8000)
        await self.page.wait_for_timeout(900)
        if item.get("tag") == "input" or item.get("role") in ("combobox", "textbox"):
            await self.page.keyboard.type(option, delay=50)
            await self.page.wait_for_timeout(1200)
        frame = self.frames[ref]
        options = frame.locator('[role="option"], [role="menuitem"], li[role], [data-automation-id="promptOption"]')
        count = await options.count()
        seen = []
        for i in range(min(count, 60)):
            o = options.nth(i)
            if not await o.is_visible():
                continue
            t = re.sub(r"\s+", " ", (await o.inner_text()).strip())
            seen.append(t)
            if option.lower() in t.lower():
                if not allowed(kind, self.settings, t):
                    raise ToolRefusal("that option is the candidate's to choose")
                await o.click(timeout=8000)
                self.filled += 1
                await self._settle()
                return f"chose {t!r}"
        return f"no visible option like {option!r}; visible: {' | '.join(seen[:30]) or 'none'}"

    async def click(self, ref: int) -> str:
        item = self.items.get(ref) or {}
        frame = self.frames.get(ref)
        if any(k in (getattr(frame, "url", "") or "") for k in ("recaptcha", "hcaptcha", "turnstile")) \
                or re.search(r"not a robot|no soy un robot|captcha", item.get("label", ""), re.I):
            raise ToolRefusal("CAPTCHAs are the candidate's: call ask_you with kind other")
        words = f"{item.get('label', '')}"
        if EASY_APPLY.search(words) and "linkedin." in (self.page.url or ""):
            raise ToolRefusal("LinkedIn Easy Apply is the candidate's to click through; call "
                              "ask_you with kind easy_apply")
        if SENDS.search(words) and self.filled:
            raise ToolRefusal(f"[{ref}] {words!r} sends the application"
                              + ("; use submit when the form is complete" if self.settings.get("submit")
                                 else "; the candidate presses it"))
        if ENTRY_ONLY.search(words) and self.filled:
            raise ToolRefusal(f"[{ref}] {words!r} may send the filled form; the candidate presses it")
        if COOKIES_ALL.search(words):
            raise ToolRefusal("decline optional cookies instead (the 'reject' or 'necessary only' button)")
        if item.get("type") in ("checkbox", "radio") or item.get("role") in ("checkbox", "radio", "switch"):
            kind = sensitive(item)
            if kind == "password" or not allowed(kind, self.settings, item.get("label", "")):
                raise ToolRefusal(f"[{ref}] {words!r} is the candidate's to answer")
            self.filled += 1
        await self._loc(ref).click(timeout=10000)
        try:
            await self.page.wait_for_load_state("domcontentloaded", timeout=8000)
        except Exception:  # noqa: BLE001
            pass
        await self.page.wait_for_timeout(1500)
        return f"clicked [{ref}]"

    async def upload(self, ref: int, which: str) -> str:
        path = self.files.get(which)
        if not path or not path.exists():
            return f"there is no {which} file for this application"
        item = self.items.get(ref) or {}
        loc = self._loc(ref)
        if item.get("type") == "file":
            await loc.set_input_files(str(path), timeout=10000)
        else:
            # A button that opens the file picker.
            async with self.page.expect_file_chooser(timeout=10000) as fc:
                await loc.click()
            await (await fc.value).set_files(str(path))
        self.filled += 1
        await self.page.wait_for_timeout(2500)
        return f"uploaded {path.name}"

    async def fill_password(self, ref: int, purpose: str) -> str:
        """Type this site's password. The value comes from the keychain and never reaches
        the model. `purpose` is "sign_in" or "register" (also for a confirm field)."""
        item = self.items.get(ref) or {}
        if item.get("type") != "password" and sensitive(item) != "password":
            raise ToolRefusal(f"[{ref}] is not a password field")
        site = apply_settings.site_of(self.page.url)
        creating = purpose == "register"
        known = apply_settings.account(site)
        if creating and not self.settings.get("register"):
            raise ToolRefusal("registering is switched off; call ask_you with kind sign_in")
        if creating and known and known.get("made_by") == "you":
            raise ToolRefusal(f"the candidate already has an account on {site}; call ask_you with kind sign_in")
        if creating and not known and site not in self.asked:
            # They may well have an account here already: they are asked before any
            # account is made, and only "carry on" without signing in lets it register.
            raise ToolRefusal("first ask whether they already have an account: call ask_you with kind "
                              "sign_in and say 'Sign in if you already have an account here; if not, "
                              "press Carry on and jobagent will register'")
        if creating and not self.settings.get("email"):
            raise ToolRefusal("no account email in the settings; call ask_you")
        pw = apply_settings.password_for(site, creating)
        if not pw:
            raise ToolRefusal(("no generic password saved in Settings; call ask_you" if creating else
                               f"jobagent holds no password for {site}: if the candidate may already have an "
                               "account here, call ask_you with kind sign_in; if not, and registering is on, register"))
        loc = self._loc(ref)
        await loc.fill(pw, timeout=8000)
        if creating:
            apply_settings.record_account(site, self.settings["email"])
        self.filled += 1
        await self._settle()
        return f"typed the {site} password"

    async def submit(self, ref: int) -> str:
        if not self.settings.get("submit"):
            raise ToolRefusal("'submit for me' is off; call finish and the candidate presses Submit")
        if "linkedin." in (self.page.url or ""):
            raise ToolRefusal("never on LinkedIn")
        await self._loc(ref).click(timeout=10000)
        await self.page.wait_for_timeout(4000)
        self.submitted = True
        return f"clicked [{ref}]; look to confirm it was sent"

    async def goto(self, url: str) -> str:
        if not url.lower().startswith(("http://", "https://")):
            raise ToolRefusal("only web addresses")
        await self.page.goto(url, wait_until="domcontentloaded", timeout=60000)
        return f"opened {self.page.url}"


class ToolRefusal(Exception):
    pass


def _plain(error: str) -> str:
    """A browser or model error as something a person can act on."""
    e = (error or "").strip()
    low = e.lower()
    if "timeout" in low and ("exceeded" in low or "ms" in low):
        return "the page didn't respond in time (it may still be loading, or the element is covered)"
    if "net::err_" in low:
        return "the page didn't load (" + re.search(r"net::(err_[a-z_]+)", low).group(1).replace("_", " ") + ")"
    if "has been closed" in low or "target closed" in low:
        return "the browser tab was closed"
    if "not visible" in low or "outside of the viewport" in low or "intercepts pointer events" in low:
        return "the element is hidden or covered by something else on the page"
    if "not attached" in low or "detached" in low:
        return "the page changed while it was acting; it will look again"
    if "rate limit" in low or "usage limit" in low or "overloaded" in low:
        return "the AI model is busy or your usage limit was reached; try again later"
    if "not logged in" in low or "authentication" in low or "/login" in low:
        return "Claude Code isn't signed in on this computer (run claude and log in)"
    return e.splitlines()[0][:200] if e else "unknown error"


SYSTEM = """You fill in a job application form in a real browser for the candidate, using
only the material given to you. You are the candidate's assistant; they watch the window.

How to work:
- Call look to see the page: its text and every element, each with a [ref]. Refs change
  after every look; act only on refs from the latest look.
- Use fill_many to fill several text fields in one call. Use choose for dropdowns, click
  for buttons, radios, checkboxes and "Next"/"Continue"/"Add" controls, upload for the CV
  and cover letter files, type_keys for fields that need real keystrokes (some dates).
- After moving to a new page, look again. If a field turns red or an error appears, fix it.
- Many forms let you upload the CV first and then pre-fill from it: upload it, then check
  and correct what they filled in.
- The files are always THIS application's CV and cover letter (their names are given
  below). Portals often keep a CV from an earlier application or the candidate's profile
  already attached: never keep it. Remove or replace it (the portal's delete, replace or
  "x" control), upload this application's file, and look again to confirm the file name
  shown is the one given below. Do the same for a cover letter already attached. If an
  old file cannot be removed, say so in finish.
- In finish, name the CV and cover letter files the form now shows as attached.

Rules:
- Use only facts in the material. Never invent a date, a grade, a number or a skill. When
  the material does not answer a field, leave it and list it in finish.
- Dates: use the format the field shows. Start and end months come from the career record.
- Write answers in the language of the form. Everything you say to the candidate (ask_you,
  finish, your notes) is in English, whatever the form's language.
- Free-text questions ("why this role?"): answer briefly from the cover letter and the
  record, in the candidate's voice, with no claims beyond the material.
- Passwords: never type one yourself. Use fill_password on the field: purpose "sign_in"
  for a sign-in form, "register" for a new account's password and its confirm field.
  The username is the account email in the settings below.
- Accounts: the candidate may already have an account on this site; jobagent keeps no
  password for those, they sign in themselves. On a sign-in page, try fill_password with
  purpose "sign_in": it only works on sites jobagent registered. If it is refused, call
  ask_you with kind sign_in. Register only when the settings allow it and the site offers
  it; if it then says the email already has an account, stop and call ask_you with kind
  sign_in and existing_account true. Never use "forgot password".
- Account verification (a code or link sent by email): call ask_you with kind verify.
- CAPTCHAs ("I'm not a robot"): never try them. Call ask_you with kind other.
- Once you have called ask_you, stop: do nothing more in the window until you are told
  to carry on. The candidate is using it.
- LinkedIn: on a LinkedIn job page, use the button that applies on the company's site.
  If the only way is Easy Apply, call ask_you with kind easy_apply: that is theirs.
- Elements marked [candidate answers this] are theirs: list them in finish. Equality
  questions marked [only 'prefer not to say'] take only that kind of option.
- Cookie banners: decline optional cookies.
- Sending: if the settings say you may submit, check every page is complete and correct,
  then use submit on the final button, look to confirm it was sent, and call finish. If
  not, stop before it and call finish. If you are stuck, call ask_you with kind other.
- Be economical: each look is expensive, so fill everything visible before looking again."""


def _material(conn, app_id: int, note: str = "", submit: bool = False, files: dict | None = None,
              settings: dict | None = None) -> str:
    row = db.get_application(conn, app_id) or {}
    parts = [f"Job: {row.get('title')} at {row.get('company')}"]
    try:
        cv_text = DocxPackage.load(row["cv_path"]).extract_text() if row.get("cv_path") else ""
    except Exception:  # noqa: BLE001
        cv_text = ""
    parts += ["\n=== The CV sent with this application ===\n" + cv_text,
              "\n=== The cover letter ===\n" + (row.get("cover_letter") or "(none)"),
              "\n=== The candidate's career record (the source of truth) ===\n" + load_career()]
    facts = db.evidence_for_application(conn, app_id)
    if facts:
        parts.append("\n=== Facts the candidate added ===\n" + "\n".join(f"- {f}" for f in facts))
    files = files or {}
    names = [f"CV file to attach (upload with which='cv'): {Path(files['cv']).name}" if files.get("cv") else "CV file: (none)",
             f"Cover letter file to attach (upload with which='letter'): {Path(files['letter']).name}"
             if files.get("letter") else "Cover letter file: (none)"]
    parts.append("\n=== This application's files ===\n" + "\n".join(names))
    st = apply_settings.load() | (settings or {})
    answers = [f"Account email (username on employer sites): {st['email'] or '(not set)'}",
               f"You may register accounts: {'yes' if st['register'] else 'no'}",
               f"You may submit the application: {'yes, the candidate asked you to' if submit else 'no, stop before it'}",
               f"Equality questions: {'answer prefer not to say' if st['decline_equality'] else 'leave to the candidate'}"]
    for key, label in (("notice_period", "Notice period"), ("work_authorisation", "Right to work"),
                       ("salary", "Salary expectation"), ("address_street", "Address: street"),
                       ("address_postcode", "Address: postcode"), ("address_city", "Address: city"),
                       ("address_region", "Address: province/region"), ("address_country", "Address: country")):
        if st[key]:
            answers.append(f"{label}: {st[key]}")
    parts.append("\n=== The candidate's settings and standard answers ===\n" + "\n".join(answers))
    if note:
        parts.append("\n=== What the candidate says about this form ===\n" + note)
    return "\n".join(parts)


def _tools(f: FormFiller):
    from claude_agent_sdk import create_sdk_mcp_server, tool

    def ok(text):
        return {"content": [{"type": "text", "text": text}]}

    async def guarded(what, coro):
        """Run one action, saying what it is in the window and in the panel, and putting
        a refusal or failure in plain words where they can see it."""
        await f.banner(f"{what}…")
        try:
            res = await coro
            f.log.append(what)
            return ok(res)
        except ToolRefusal as e:
            f.log.append(f"Not allowed: {what} ({e})")
            return ok(f"Refused: {e}")
        except Exception as e:  # noqa: BLE001 - report to the agent; it can look again
            msg = _plain(str(e))
            f.log.append(f"Couldn't do it: {what} ({msg})")
            f.problems.append(f"{what}: {msg}")
            await f.banner(f"Problem: {what}: {msg}", "bad")
            return ok(f"Failed: {msg}. Look again before retrying.")

    @tool("look", "See the current page: its text and its elements with refs.", {})
    async def look(args):
        await f.banner("Reading the page…")
        try:
            return ok(await f.snapshot())
        except Exception as e:  # noqa: BLE001
            f.problems.append(f"Couldn't read the page: {_plain(str(e))}")
            return ok(f"Failed to read the page: {_plain(str(e))}")

    @tool("fill_many", "Fill several text fields. fields: list of {ref, text}.",
          {"type": "object", "properties": {"fields": {"type": "array", "items": {
              "type": "object", "properties": {"ref": {"type": "integer"}, "text": {"type": "string"}},
              "required": ["ref", "text"]}}}, "required": ["fields"]})
    async def fill_many(args):
        out = []
        for fld in args.get("fields", []):
            res = await guarded(f"Filling {f.name_of(fld['ref'])}", f.fill(int(fld["ref"]), str(fld["text"])))
            out.append(res["content"][0]["text"])
        return ok("\n".join(out))

    @tool("type_keys", "Click a field and type into it key by key.", {"ref": int, "text": str})
    async def type_keys(args):
        return await guarded(f"Typing into {f.name_of(args['ref'])}", f.type_keys(int(args["ref"]), args["text"]))

    @tool("press", "Press a key, e.g. Tab, Escape, ArrowDown.", {"key": str})
    async def press(args):
        return await guarded(f"Pressing {args['key']}", f.press(args["key"]))

    @tool("choose", "Pick an option in a dropdown (native or custom) by its visible text.",
          {"ref": int, "option": str})
    async def choose(args):
        return await guarded(f"Choosing {args['option'][:40]!r} in {f.name_of(args['ref'])}",
                             f.choose(int(args["ref"]), args["option"]))

    @tool("click", "Click a button, link, radio or checkbox. Never used to submit.", {"ref": int})
    async def click(args):
        return await guarded(f"Clicking {f.name_of(args['ref'])}", f.click(int(args["ref"])))

    @tool("upload", "Attach the candidate's file. which: 'cv' or 'letter'.", {"ref": int, "which": str})
    async def upload(args):
        return await guarded("Attaching your " + ("cover letter" if args["which"] == "letter" else "CV"),
                             f.upload(int(args["ref"]), args["which"]))

    @tool("open_url", "Open a web address in the form's tab.", {"url": str})
    async def open_url(args):
        return await guarded(f"Opening {args['url'][:70]}", f.goto(args["url"]))

    @tool("fill_password", "Type this site's password into a password field. purpose: "
          "'sign_in' or 'register'. You never see the password.", {"ref": int, "purpose": str})
    async def fill_password(args):
        return await guarded("Typing your password" if args["purpose"] == "sign_in" else "Setting the new account's password",
                             f.fill_password(int(args["ref"]), args["purpose"]))

    @tool("submit", "Press the button that sends the application. Only when allowed and the "
          "form is complete.", {"ref": int})
    async def submit(args):
        return await guarded("Submitting the application", f.submit(int(args["ref"])))

    @tool("ask_you", "Stop and ask the candidate to do something in the window. kind: "
          "sign_in, verify, easy_apply or other. existing_account: true when the site says "
          "their email already has an account.",
          {"type": "object", "properties": {"message": {"type": "string"}, "kind": {"type": "string"},
                                            "existing_account": {"type": "boolean"}},
           "required": ["message", "kind"]})
    async def ask_you(args):
        kind = args.get("kind") if args.get("kind") in ("sign_in", "verify", "easy_apply", "other") else "other"
        f.state, f.message, f.need = "needs_you", args["message"], kind
        if kind == "verify" and f.page is not None:
            apply_settings.record_account(apply_settings.site_of(f.page.url),
                                          f.settings.get("email", ""), verified=False)
        if kind == "sign_in" and f.page is not None:
            f.asked.add(apply_settings.site_of(f.page.url))
        if kind == "sign_in" and args.get("existing_account") and f.page is not None:
            # Their own account: never registered over again, and never a password kept.
            apply_settings.record_account(apply_settings.site_of(f.page.url),
                                          f.settings.get("email", ""), made_by="you")
        f.log.append(f"Waiting for you: {args['message']}")
        await f.banner(f"Waiting for you: {args['message'][:200]} Then press Carry on in jobagent.", "wait")
        return ok("The candidate has been asked. End your turn now.")

    @tool("finish", "Report and stop: what you filled, and what is left for the candidate.",
          {"type": "object", "properties": {"summary": {"type": "string"},
                                            "left_for_candidate": {"type": "array", "items": {"type": "string"}}},
           "required": ["summary", "left_for_candidate"]})
    async def finish(args):
        f.state, f.summary = "done", args["summary"]
        f.left = [str(x) for x in args.get("left_for_candidate", [])]
        f.log.append("Finished: " + args["summary"][:300])
        await f.banner("Done. " + ("Check the form, then submit it." if not f.settings.get("submit") else "Checking it was sent."), "ok")
        return ok("Reported. End your turn now.")

    tools = [look, fill_many, type_keys, press, choose, click, upload, fill_password, submit,
             open_url, ask_you, finish]
    server = create_sdk_mcp_server("form", tools=tools)
    return server, [f"mcp__form__{t.name}" for t in tools]


async def run_agent(f: FormFiller, conn, note: str = "", resume: bool = False,
                    submit_now: bool = False) -> None:
    """One agent run on the open tab. Whether it may press Submit is the candidate's
    choice for this run (`f.settings["submit"]`), made with the button they pressed."""
    from claude_agent_sdk import AssistantMessage, ClaudeAgentOptions, ClaudeSDKClient, TextBlock
    f.state, f.message = "running", ""
    f.problems = []
    started = time.monotonic()
    await f.banner("Starting…")
    server, names = _tools(f)
    options = ClaudeAgentOptions(
        system_prompt=SYSTEM, mcp_servers={"form": server}, allowed_tools=names, tools=[],
        max_turns=MAX_TURNS, model=llm.model(None), setting_sources=["user"],
        env={"JOBAGENT_BACKGROUND": "1"})
    if submit_now:
        ask = ("\n\nThe candidate has checked the form and asks you to send it now. Look at the "
               "page; if anything required is still empty or wrong, fix it if the material allows, "
               "otherwise call ask_you. Then use submit on the button that sends it, look to "
               "confirm it was sent, and call finish.")
    elif resume:
        ask = "\n\nThe candidate has done what you asked and says carry on. Look at the page and continue."
    else:
        ask = "\n\nThe form's page is open. Look at it and start."
    prompt = _material(conn, f.app_id, note, submit=bool(f.settings.get("submit")), files=f.files,
                       settings=f.settings) + ask
    try:
        async with ClaudeSDKClient(options=options) as client:
            await client.query(prompt)
            async for m in client.receive_response():
                if isinstance(m, AssistantMessage):
                    for b in m.content:
                        if isinstance(b, TextBlock) and b.text.strip():
                            f.log.append("Thinking: " + b.text.strip()[:400])
        if f.state == "running":
            f.state, f.message = "stopped", ("It stopped without saying why"
                                             + (f": the last problem was {f.problems[-1]}" if f.problems else "")
                                             + ". Look at the window, then fill it in again or carry on.")
            await f.banner(f.message, "bad")
        if f.submitted and f.state == "done":
            # Sent by jobagent: it is filed as applied, as if they had pressed Submit.
            f.state = "submitted"
            db.update_application(conn, f.app_id, status="applied")
    except asyncio.CancelledError:
        f.state, f.message = "stopped", "Stopped by you. The window stays open."
        await f.banner("Stopped by you. The window is yours.", "bad")
        raise
    except Exception as e:  # noqa: BLE001
        log.exception("form fill failed")
        f.state, f.message = "failed", f"It stopped with an error: {_plain(str(e))}"
        f.problems.append(f.message)
        await f.banner(f.message, "bad")
    finally:
        f.log.append(f"({round(time.monotonic() - started)}s)")
        save_report(conn, f)


def report(f: FormFiller) -> dict:
    return {"state": f.state, "message": f.message, "need": f.need, "summary": f.summary,
            "left": f.left, "log": f.log[-60:], "open": f.is_open, "now": f.now,
            "problems": f.problems[-5:]}


def save_report(conn, f: FormFiller) -> None:
    row = db.get_application(conn, f.app_id) or {}
    if row.get("cv_path"):
        try:
            (Path(row["cv_path"]).parent / REPORT_FILE).write_text(
                json.dumps(report(f) | {"open": False}, indent=2, ensure_ascii=False))
        except OSError:
            pass


def saved_report(conn, app_id: int) -> dict | None:
    row = db.get_application(conn, app_id) or {}
    if not row.get("cv_path"):
        return None
    p = Path(row["cv_path"]).parent / REPORT_FILE
    try:
        return json.loads(p.read_text()) if p.exists() else None
    except (OSError, json.JSONDecodeError):
        return None
