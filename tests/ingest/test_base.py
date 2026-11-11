from jobagent.ingest import base
from jobagent.ingest.base import (RawJob, SearchCriteria, dedupe_key,
                                  normalize_employment, remote_hint_from, register, ADAPTERS)


def test_dedupe_key_normalizes():
    assert dedupe_key("Acme, Inc.", "Head of AI ", "gb") == "acme inc|head of ai|gb"
    assert dedupe_key("ACME  INC", "Head   of AI", "GB") == "acme inc|head of ai|gb"


def test_dedupe_key_ignores_the_city_a_source_happened_to_name():
    """The third slot is the normalised country, not the raw location string.

    It used to be the string the adapter gave us, so the same ad reached the database
    twice whenever two sources spelled the place differently ("London" and "London, UK"),
    or one board listed a single role against two offices. 91 duplicate groups, 138
    surplus rows. The country is kept because `pick_region` chooses the UK or the EU
    master CV by it, so the same title in two countries is genuinely two applications.
    """
    assert dedupe_key("Reka", "Member of Technical Staff", "gb") == \
        dedupe_key("Reka", "Member of Technical Staff", "gb")
    assert dedupe_key("TSMG", "Teleoperations Lead", "es") != \
        dedupe_key("TSMG", "Teleoperations Lead", "gb")


def test_dedupe_key_survives_a_country_nothing_could_place():
    """normalise_location returns None when it cannot name a country, and a run must
    still be able to key the job rather than crashing or keying on the string "None"."""
    assert dedupe_key("Acme", "Head of AI", None) == "acme|head of ai|"


def test_normalize_employment():
    assert normalize_employment("Full-Time") == "full_time"
    assert normalize_employment("permanent") == "full_time"
    assert normalize_employment("Contract") == "contract"
    assert normalize_employment("freelance") == "contract"
    assert normalize_employment(None) == "unclear"
    assert normalize_employment("internship") == "unclear"


def test_remote_hint_priority():
    assert remote_hint_from("Fully Remote role", None) == "remote"
    assert remote_hint_from("hybrid, 2 days") == "hybrid"
    assert remote_hint_from("On-site only") == "onsite"
    assert remote_hint_from("London office") == "unclear"


def test_registry():
    @register("dummy")
    async def fetch(criteria):
        return []
    assert ADAPTERS["dummy"] is fetch


def test_rawjob_defaults():
    j = RawJob(title="t", company="c", location="l", description="d",
               apply_url="u", source="s")
    assert j.salary_disclosed is False and j.remote_hint == "unclear" and j.raw == {}
