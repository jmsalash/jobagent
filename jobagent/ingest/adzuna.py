import httpx

from jobagent import config
from jobagent.ingest.countries import share
from jobagent.ingest.base import (AdapterSkip, RawJob, SearchCriteria,
                                  normalize_employment, register, remote_hint_from)

CURRENCY = {"gb": "GBP", "ch": "CHF", "pl": "PLN", "se": "SEK", "dk": "DKK", "no": "NOK"}


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=30)


# The countries Adzuna has a site for: one request each, there is no Europe-wide search.
SUPPORTED = {"at", "be", "ch", "de", "es", "fr", "gb", "it", "nl", "pl",
             "au", "br", "ca", "in", "mx", "nz", "sg", "us", "za"}


@register("adzuna")
async def fetch(criteria: SearchCriteria) -> list[RawJob]:
    app_id, app_key = config.get("ADZUNA_APP_ID"), config.get("ADZUNA_APP_KEY")
    if not app_id or not app_key:
        raise AdapterSkip("adzuna: ADZUNA_APP_ID/ADZUNA_APP_KEY not configured")
    places = [c for c in criteria.places() if c in SUPPORTED]
    per = share(criteria.max_results, len(places)) if len(places) > 1 else criteria.max_results
    jobs: list[RawJob] = []
    failure = None
    for country in places:
        try:
            jobs.extend(await _one(country, criteria.query, per, app_id, app_key))
        except RuntimeError as e:
            failure = failure or e  # one country failing does not lose the others
    if failure and not jobs:
        raise failure
    return jobs


async def _one(country: str, query: str, wanted: int, app_id: str, app_key: str) -> list[RawJob]:
    url = f"https://api.adzuna.com/v1/api/jobs/{country}/search/1"
    params = {"app_id": app_id, "app_key": app_key, "what": query,
              "results_per_page": min(wanted, 50),
              "content-type": "application/json"}
    async with _client() as client:
        resp = await client.get(url, params=params)
        try:
            resp.raise_for_status()
        except httpx.HTTPStatusError as e:
            # httpx's error message embeds the full request URL (app_id/app_key in the
            # query string); re-raise sanitized so credentials never reach persisted logs.
            raise RuntimeError(
                f"adzuna HTTP {e.response.status_code} from api.adzuna.com") from None
    jobs = []
    for r in resp.json().get("results", []):
        smin, smax = r.get("salary_min"), r.get("salary_max")
        jobs.append(RawJob(
            title=r.get("title", ""), company=(r.get("company") or {}).get("display_name", ""),
            location=(r.get("location") or {}).get("display_name", ""),
            description=r.get("description", ""), apply_url=r.get("redirect_url", ""),
            source="adzuna", country=country,
            salary_min=int(smin) if smin else None, salary_max=int(smax) if smax else None,
            salary_currency=CURRENCY.get(country, "EUR") if smin or smax else None,
            salary_disclosed=bool(smin or smax),
            remote_hint=remote_hint_from(r.get("title"), r.get("description")),
            employment_hint=normalize_employment(r.get("contract_time")),
            raw=r))
    return jobs
