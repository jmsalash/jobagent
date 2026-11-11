"""The countries a search can cover, and the "eu" shorthand.

A search names its countries once ("eu", "gb", "ch"...). The run treats them as one
search: every job site is asked once per role, with the whole list. Sites that only
search one country per request (Adzuna, Indeed) go through the list themselves and
share one result budget across it, so ten countries do not mean ten times the ads.
"""

EU = ["at", "be", "bg", "hr", "cy", "cz", "dk", "ee", "fi", "fr", "de", "gr", "hu", "ie",
      "it", "lv", "lt", "lu", "mt", "nl", "pl", "pt", "ro", "sk", "si", "es", "se"]

# Every country the picker offers, with the name shown and the name Indeed knows it by.
NAMES = {
    "at": "Austria", "be": "Belgium", "bg": "Bulgaria", "hr": "Croatia", "cy": "Cyprus",
    "cz": "Czechia", "dk": "Denmark", "ee": "Estonia", "fi": "Finland", "fr": "France",
    "de": "Germany", "gr": "Greece", "hu": "Hungary", "ie": "Ireland", "it": "Italy",
    "lv": "Latvia", "lt": "Lithuania", "lu": "Luxembourg", "mt": "Malta",
    "nl": "Netherlands", "pl": "Poland", "pt": "Portugal", "ro": "Romania",
    "sk": "Slovakia", "si": "Slovenia", "es": "Spain", "se": "Sweden",
    "gb": "United Kingdom", "ch": "Switzerland", "no": "Norway", "is": "Iceland",
}
OUTSIDE_EU = ["gb", "ch", "no", "is"]
SHORTHANDS = {"eu": EU}


def expand(codes) -> list[str]:
    """The countries a stored list means: "eu" opens up, duplicates go, order is kept."""
    out: list[str] = []
    for c in codes or []:
        c = str(c).strip().lower()
        if c == "uk":
            c = "gb"
        for x in SHORTHANDS.get(c, [c]):
            if x and x not in out:
                out.append(x)
    return out


def share(total: int, n: int, floor: int = 10) -> int:
    """Each country's slice of one search's result budget."""
    return max(floor, -(-total // max(1, n)))


def region_name(codes: list[str]) -> str:
    """How a search engine is told where to look, in one phrase."""
    if len(codes) > 3:
        return "Europe"
    return " or ".join(NAMES.get(c, c.upper()) for c in codes)
