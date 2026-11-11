import pytest
from jobagent.core.place import city_key, normalise_location


@pytest.mark.parametrize("raw", ["London", "London, UK", "London, ENG, GB",
                                 "London, England, United Kingdom"])
def test_the_four_spellings_of_london_become_one_place(raw):
    # The reason this module exists: one fetch produced 329 distinct location strings for
    # roughly two dozen real places, so London alone was split across three buckets and a
    # location filter built on the raw column could only ever be wrong.
    assert city_key(normalise_location(raw)["city"]) == "london"


@pytest.mark.parametrize("raw,expected", [
    ("London, UK", "gb"), ("London, ENG, GB", "gb"),
    ("London, England, United Kingdom", "gb"),
    ("London", None),  # names no country, and there is a London in Ontario
])
def test_a_country_is_read_never_inferred_from_the_city(raw, expected):
    # Guessing gb from the word London would be right almost always and silently wrong
    # the rest of the time. The adapter's own country column fills the gap instead: it
    # covers 29 of the 30 bare-"London" rows in the real data.
    assert normalise_location(raw)["country"] == expected
    assert normalise_location(raw, "gb")["country"] == "gb"


@pytest.mark.parametrize("raw", ["Madrid", "Madrid, MD, ES", "Madrid, Comunidad de Madrid"])
def test_madrid_survives_its_region_being_spelled_three_ways(raw):
    assert city_key(normalise_location(raw)["city"]) == "madrid"


def test_a_country_with_no_city_is_a_country_not_a_city():
    # 'España' was the single most common location string in the data. It must not become
    # a city called España, and it must not be dropped.
    p = normalise_location("España")
    assert p["country"] == "es" and p["city"] is None


def test_accents_do_not_split_a_city_in_two():
    assert city_key(normalise_location("Málaga, AN, ES")["city"]) == \
        city_key(normalise_location("Malaga, ES")["city"])


def test_an_arrangement_is_not_a_place():
    p = normalise_location("En remoto, ES")
    assert p["city"] is None and p["country"] == "es" and p["remote_only_text"]
    assert normalise_location("Worldwide")["city"] is None


def test_a_multiword_town_keeps_its_whole_name():
    assert normalise_location("Sant Quirze del Vallès, CT, ES")["city"] == \
        "Sant Quirze del Vallès"
    assert normalise_location("Newcastle upon Tyne, ENG, GB")["city"] == "Newcastle upon Tyne"


def test_the_adapter_country_is_used_only_when_the_text_names_none():
    assert normalise_location("Bristol", "gb")["country"] == "gb"
    # Text wins: an adapter tagging a Spanish city as gb must not override the string.
    assert normalise_location("Barcelona, ES", "gb")["country"] == "es"


def test_nothing_at_all_is_unknown_rather_than_a_guess():
    p = normalise_location("")
    assert p == {"city": None, "country": None, "remote_only_text": False}
    assert normalise_location(None)["city"] is None
    assert city_key(None) is None
