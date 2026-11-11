import asyncio

from jobagent.ingest.countries import NAMES, region_name, share
from jobagent.ingest.base import (AdapterSkip, RawJob, SearchCriteria,
                                  normalize_employment, register)

# Indeed has a site per country, named the way jobspy expects.
COUNTRY_INDEED = {c: ("UK" if c == "gb" else n) for c, n in NAMES.items()
                  if c not in ("is",)}  # no Indeed Iceland


def _import_jobspy():
    try:
        import jobspy  # type: ignore
        return jobspy
    except ImportError:
        return None


@register("jobspy")
async def fetch(criteria: SearchCriteria) -> list[RawJob]:
    lib = _import_jobspy()
    if lib is None:
        raise AdapterSkip("jobspy: python-jobspy not installed (pip install '.[scrapers]')")
    # Indeed: one site per country, sharing the search's budget. Google Jobs: one
    # search over the whole region.
    places = [c for c in criteria.places() if c in COUNTRY_INDEED]
    per = share(criteria.max_results, len(places)) if len(places) > 1 else criteria.max_results
    calls = [(c, dict(site_name=["indeed"], search_term=criteria.query, results_wanted=per,
                      country_indeed=COUNTRY_INDEED[c])) for c in places]
    region = criteria.places()
    calls.append((region[0] if len(region) == 1 else None,
                  dict(site_name=["google"], search_term=criteria.query,
                       google_search_term=f"{criteria.query} jobs in {region_name(region)}",
                       results_wanted=criteria.max_results)))
    rows: list[tuple[str | None, dict]] = []
    failure = None
    for country, kw in calls:
        try:
            df = await asyncio.to_thread(lib.scrape_jobs, **kw)
        except Exception as e:  # noqa: BLE001 - one country failing does not lose the rest
            failure = failure or e
            continue
        rows.extend((country, r) for r in df.to_dict("records"))
    if failure and not rows:
        raise failure
    jobs = []
    for country, r in rows:
        smin, smax = r.get("min_amount"), r.get("max_amount")
        jobs.append(RawJob(
            title=str(r.get("title") or ""), company=str(r.get("company") or ""),
            location=str(r.get("location") or ""), description=str(r.get("description") or ""),
            apply_url=str(r.get("job_url") or ""), source="jobspy",
            country=country,
            salary_min=int(smin) if smin else None, salary_max=int(smax) if smax else None,
            salary_currency=r.get("currency") if smin or smax else None,
            salary_disclosed=bool(smin or smax),
            remote_hint="remote" if r.get("is_remote") else "unclear",
            employment_hint=normalize_employment(str(r.get("job_type") or "")), raw={}))
    return jobs
