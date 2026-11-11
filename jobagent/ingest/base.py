import re
from dataclasses import dataclass, field
from typing import Callable


@dataclass
class RawJob:
    title: str
    company: str
    location: str
    description: str
    apply_url: str
    source: str
    country: str | None = None
    salary_min: int | None = None
    salary_max: int | None = None
    salary_currency: str | None = None
    salary_disclosed: bool = False
    remote_hint: str = "unclear"
    employment_hint: str = "unclear"
    raw: dict = field(default_factory=dict)


@dataclass
class SearchCriteria:
    query: str
    country: str = "gb"
    max_results: int = 50
    # The whole list for one search. Sites that take one country per request go
    # through it themselves; the rest ignore it.
    countries: list[str] = field(default_factory=list)

    def places(self) -> list[str]:
        return self.countries or [self.country]


class AdapterSkip(Exception):
    pass


def dedupe_key(company: str, title: str, country: str | None) -> str:
    """What makes two fetched ads the same job.

    The third slot is the NORMALISED COUNTRY, never the location string an adapter
    happened to send. Keyed on the raw string, the same ad arrived twice whenever two
    sources spelled the place differently ("London" and "London, UK", "Madrid" and
    "Madrid, MD, ES"), or one board listed a single role against two offices: 91
    duplicate groups and 138 surplus rows on real data, five of them sitting in the
    Scored list offering a pack each.

    The country stays in the key rather than being dropped as well, because
    `cv.masters.pick_region` chooses the UK master CV or the EU one by country. The same
    title in London and in Madrid is two applications with two phone numbers, not one.

    `country` may be None, which is `normalise_location`'s honest answer when nothing in
    the ad names a place; those jobs group together on the empty slot.
    """
    def norm(s: str | None) -> str:
        s = re.sub(r"[^\w\s]", " ", (s or "").lower())
        return re.sub(r"\s+", " ", s).strip()
    return f"{norm(company)}|{norm(title)}|{norm(country)}"


FULL_TIME = {"full-time", "full_time", "fulltime", "full time", "permanent"}
CONTRACT = {"contract", "contractor", "freelance", "temporary", "temp"}


def normalize_employment(text: str | None) -> str:
    t = (text or "").strip().lower()
    if t in FULL_TIME:
        return "full_time"
    if t in CONTRACT:
        return "contract"
    return "unclear"


def remote_hint_from(*texts: str | None) -> str:
    blob = " ".join(t.lower() for t in texts if t)
    if re.search(r"\bremote\b", blob):
        return "remote"
    if "hybrid" in blob:
        return "hybrid"
    if re.search(r"\bon.?site\b", blob):
        return "onsite"
    return "unclear"


ADAPTERS: dict[str, Callable] = {}


def register(name: str):
    def deco(fn):
        ADAPTERS[name] = fn
        return fn
    return deco
