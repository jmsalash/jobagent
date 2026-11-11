"""How jobagent applies for the candidate: what it may do on its own, the answers it gives
to the questions every form asks, and the accounts it holds on employer sites.

Settings live in data/apply-settings.json. jobagent keeps exactly one password: the
candidate's generic password for accounts it creates, in the operating system's keychain
(macOS Keychain, Windows Credential Locker, Secret Service on Linux). Only the code reads
it, to type it into a password field; the model filling the form never sees it. Accounts
the candidate already had are theirs to sign in to, in jobagent's window, which then
remembers the session. No other password is ever stored.
"""
import json
from datetime import date
from urllib.parse import parse_qs, urlparse

from jobagent import paths

SERVICE = "jobagent"
DEFAULT_KEY = "__default__"

DEFAULTS = {
    "email": "",                  # the username on employer sites
    "register": False,            # create accounts when a site needs one
    "notice_period": "",
    "work_authorisation": "",
    "salary": "",                 # free text, e.g. "Spain: EUR 80k; UK: GBP 110k"
    "decline_equality": True,     # answer equality questions "prefer not to say"
    # Their postal address, for the address fields forms ask for. All optional.
    "address_street": "",
    "address_postcode": "",
    "address_city": "",
    "address_region": "",         # province, state or county
    "address_country": "",
    "linkedin_stay_signed_in": True,  # keep the LinkedIn session between windows
}


def _path():
    return paths.data_dir() / "apply-settings.json"


def load() -> dict:
    try:
        saved = json.loads(_path().read_text(encoding="utf8"))
    except (OSError, ValueError):
        saved = {}
    return DEFAULTS | {k: v for k, v in saved.items() if k in DEFAULTS}


def save(changes: dict) -> dict:
    current = load()
    for k, v in changes.items():
        if k in DEFAULTS and type(v) is type(DEFAULTS[k]):
            current[k] = v
    _path().write_text(json.dumps(current, indent=2, ensure_ascii=False), encoding="utf8")
    return current


# ---- passwords, in the keychain only -----------------------------------------------

def _keyring():
    try:
        import keyring
        return keyring
    except ImportError:
        return None


def keychain_available() -> bool:
    return _keyring() is not None


def site_of(url: str) -> str:
    """The account's site: the host without "www.", so careers.x.com and x.com stay
    separate accounts, as they usually are. SuccessFactors serves many employers from one
    host (several employers on career5.successfactors.eu), each with its own
    accounts, so there the employer's company code is part of the site."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    host = host[4:] if host.startswith("www.") else host
    if "successfactors." in host:
        company = (parse_qs(parsed.query).get("company") or [""])[0]
        if company:
            return f"{host}?company={company.lower()}"
    return host


def set_default_password(password: str) -> None:
    kr = _keyring()
    if kr is None:
        raise RuntimeError("no keychain available")
    if password:
        kr.set_password(SERVICE, DEFAULT_KEY, password)
    else:
        try:
            kr.delete_password(SERVICE, DEFAULT_KEY)
        except Exception:  # noqa: BLE001 - nothing stored
            pass


def has_default_password() -> bool:
    kr = _keyring()
    return bool(kr and kr.get_password(SERVICE, DEFAULT_KEY))


def password_for(site: str, creating: bool) -> str | None:
    """The generic password, for an account jobagent is creating or one it created
    before. Never for an account the candidate already had: those they sign in to."""
    kr = _keyring()
    if kr is None:
        return None
    row = account(site)
    if creating:
        if row and row.get("made_by") == "you":
            return None
    elif not (row and row.get("made_by") == "jobagent"):
        return None
    return kr.get_password(SERVICE, DEFAULT_KEY)


# ---- the accounts list (no passwords in it) ------------------------------------------

def _accounts_path():
    return paths.data_dir() / "site-accounts.json"


def accounts() -> list[dict]:
    try:
        return json.loads(_accounts_path().read_text(encoding="utf8"))
    except (OSError, ValueError):
        return []


def account(site: str) -> dict | None:
    return next((r for r in accounts() if r["site"] == site), None)


def record_account(site: str, username: str, made_by: str = "jobagent", **changes) -> None:
    """Remember a site's account, never its password. `made_by` is "jobagent" for one it
    registered with the generic password, "you" for one the candidate already had."""
    rows = accounts()
    row = next((r for r in rows if r["site"] == site), None)
    if row is None:
        row = {"site": site, "username": username, "created": date.today().isoformat(),
               "made_by": made_by, "verified": made_by == "you"}
        rows.append(row)
    row.update(changes)
    _accounts_path().write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf8")
