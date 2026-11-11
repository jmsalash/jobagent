"""Turn the free text an adapter calls a location into something filterable.

Ten sources describe the same place ten ways. In one real fetch, London arrived as
"London", "London, UK" and "London, ENG, GB"; Madrid as "Madrid", "Madrid, MD, ES" and
"Madrid, Comunidad de Madrid"; Spain as "España", "ES" and "En remoto, ES". 329 distinct
strings for what is really a couple of dozen places, which makes a location dropdown built
from the raw column useless and a location filter built on LIKE quietly wrong.

This is deliberately a small, deterministic normaliser rather than a geocoder. It answers
two questions: which country, and which city. Anything it cannot place returns None and is
shown as "unknown" rather than guessed into the wrong bucket.
"""
import re
import unicodedata

# Country tokens as they actually appear in the data, mapped to ISO-ish codes matching
# the `country` column the adapters already fill.
_COUNTRY_TOKENS = {
    "gb": "gb", "uk": "gb", "united kingdom": "gb", "great britain": "gb",
    "england": "gb", "eng": "gb", "scotland": "gb", "sct": "gb", "wales": "gb",
    "wls": "gb", "cym": "gb", "northern ireland": "gb", "nir": "gb",
    "es": "es", "spain": "es", "espana": "es", "esp": "es",
    "ie": "ie", "ireland": "ie", "de": "de", "germany": "de", "deutschland": "de",
    "fr": "fr", "france": "fr", "nl": "nl", "netherlands": "nl",
    "pt": "pt", "portugal": "pt", "it": "it", "italy": "it", "italia": "it",
    "us": "us", "usa": "us", "united states": "us",
}

# Sub-national tokens that are not cities. Left out of the city slot so "London, ENG, GB"
# and "Madrid, Comunidad de Madrid" both reduce to the city, not the region.
_REGIONS = {
    "eng", "sct", "wls", "cym", "nir", "greater london", "south west england",
    "south east england", "north west england", "yorkshire", "greater manchester",
    "west midlands", "east midlands", "ct", "cataluna", "catalunya", "cataluia",
    "md", "an", "andalucia", "comunidad de madrid", "comunidad valenciana",
    "pais vasco", "galicia", "aragon", "castilla y leon", "region de murcia",
    "islas baleares", "canarias", "asturias", "navarra", "cantabria",
}

# Phrases that describe an arrangement rather than a place.
_NOWHERE = {"remote", "remoto", "en remoto", "worldwide", "anywhere", "home based",
            "home-based", "work from home", "teletrabajo", "hybrid", "various",
            "multiple locations", "nationwide", "n/a", "nan", "none", "null"}


def _fold(s: str) -> str:
    """Lowercase and strip accents, so Málaga and Malaga are the same key."""
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", s).strip().lower()


def normalise_location(raw: str | None, country_hint: str | None = None) -> dict:
    """`{"city": str|None, "country": str|None, "remote_only_text": bool}`.

    `city` keeps its original spelling and case for display; matching is done on the
    folded form by `city_key`. `country_hint` is the adapter's own country column, used
    only when the text itself names no country.
    """
    text = (raw or "").strip()
    country = None
    city = None
    remote_only_text = False

    parts = [p.strip() for p in re.split(r"[,/|]", text) if p.strip()]
    leftovers: list[str] = []
    for part in parts:
        folded = _fold(part)
        if folded in _COUNTRY_TOKENS:
            country = country or _COUNTRY_TOKENS[folded]
        elif folded in _NOWHERE:
            remote_only_text = True
        elif folded in _REGIONS:
            continue  # a region is neither the city nor the country
        else:
            leftovers.append(part)

    if leftovers:
        # The first thing that is not a country, a region or an arrangement is the city.
        # "Sant Quirze del Vallès, CT, ES" keeps its full name; "London, ENG, GB" is London.
        city = leftovers[0]

    if country is None and country_hint:
        country = _COUNTRY_TOKENS.get(_fold(country_hint), _fold(country_hint) or None)

    return {"city": city, "country": country, "remote_only_text": remote_only_text}


def city_key(city: str | None) -> str | None:
    """The value a filter compares on: folded, so "Málaga" and "malaga" are one bucket."""
    folded = _fold(city or "")
    return folded or None
