"""Collapsing the duplicate jobs already in the database.

Changing the dedupe key stops NEW duplicates. It does nothing for the 138 surplus rows
a year of runs on the old key already stored, five of which sit in the Scored list
offering him a pack each. These tests cover the one-off merge that clears them.
"""
import pytest

from jobagent import db
from jobagent.core.dedupe import merge_duplicate_jobs


@pytest.fixture
def conn(tmp_path):
    return db.connect(tmp_path / "t.db")


def _job(conn, *, key, company="Acme", title="Head of AI", location="London",
         country="gb", country_norm="gb", source="adzuna"):
    jid, _ = db.upsert_job(conn, dedupe_key=key, title=title, company=company,
                           location=location, source=source, apply_url=f"https://x/{key}",
                           description="d", country=country)
    conn.execute("UPDATE jobs SET country_norm = ? WHERE id = ?", (country_norm, jid))
    conn.commit()
    return jid


def test_two_spellings_of_one_place_collapse_to_a_single_job(conn):
    a = _job(conn, key="acme|head of ai|london", location="London")
    b = _job(conn, key="acme|head of ai|london uk", location="London, UK", source="reed")
    result = merge_duplicate_jobs(conn)
    remaining = [r["id"] for r in conn.execute("SELECT id FROM jobs")]
    assert remaining == [a]
    assert b not in remaining
    assert result["removed"] == 1


def test_the_same_title_in_two_countries_is_left_alone(conn):
    a = _job(conn, location="London", country="gb", country_norm="gb",
             key="acme|head of ai|london")
    b = _job(conn, location="Madrid", country="es", country_norm="es",
             key="acme|head of ai|madrid")
    merge_duplicate_jobs(conn)
    assert {r["id"] for r in conn.execute("SELECT id FROM jobs")} == {a, b}


def test_the_job_carrying_the_application_is_the_one_that_survives(conn):
    """Survivor choice is not arbitrary: an application names an output directory, a
    download URL and ids the On demand page holds in localStorage. The row he has done
    work against is the row that stays."""
    plain = _job(conn, key="acme|head of ai|london")
    worked_on = _job(conn, key="acme|head of ai|london uk", source="reed")
    db.create_application(conn, worked_on, "applied")
    merge_duplicate_jobs(conn)
    assert [r["id"] for r in conn.execute("SELECT id FROM jobs")] == [worked_on]
    assert plain not in [r["id"] for r in conn.execute("SELECT id FROM jobs")]


def test_an_application_on_a_removed_job_is_repointed_never_deleted(conn):
    """The whole point of merging rather than deleting. A pack he generated, or an
    application he has already sent, must survive the merge attached to the job that
    remains."""
    loser = _job(conn, key="acme|head of ai|london uk", source="reed")
    sent = db.create_application(conn, loser, "applied")
    db.save_analysis(conn, loser, '{"title": "Head of AI"}', '{"score": 81}')
    # Created after, so this is the newest application and its job is the survivor.
    survivor = _job(conn, key="acme|head of ai|london")
    db.create_application(conn, survivor, "scored")

    result = merge_duplicate_jobs(conn)

    row = conn.execute("SELECT job_id, status FROM applications WHERE id = ?",
                       (sent,)).fetchone()
    assert row["job_id"] == survivor
    assert row["status"] == "applied"
    assert result["repointed_applications"] == 1
    moved = conn.execute("SELECT job_id FROM analyses WHERE job_id = ?", (survivor,)).fetchone()
    assert moved is not None


def test_a_merged_away_job_id_is_never_handed_out_again(conn):
    """Application ids already have this protection because a recycled id makes a stale
    localStorage reference resolve to a different job. Job ids are held the same way by
    the Scored page and by every /api/jobs/<id>/pack link, so the floor rises here too."""
    _job(conn, key="acme|head of ai|london")
    loser = _job(conn, key="acme|head of ai|london uk", source="reed")
    merge_duplicate_jobs(conn)
    fresh = _job(conn, key="other|role|gb", company="Other", title="Role")
    assert fresh > loser


def test_survivors_are_rekeyed_so_the_next_run_recognises_them(conn):
    """Without this the merge is undone by the next run: the job survives holding its
    old location-based key, the run computes the new country-based one, finds no match,
    and inserts the duplicate all over again."""
    survivor = _job(conn, key="acme|head of ai|london uk", location="London, UK")
    merge_duplicate_jobs(conn)
    key = conn.execute("SELECT dedupe_key FROM jobs WHERE id = ?", (survivor,)).fetchone()
    assert key["dedupe_key"] == "acme|head of ai|gb"


def test_an_on_demand_job_keeps_its_null_key_so_runs_never_sweep_it_up(conn):
    """`list_jobs_by_state` uses `dedupe_key IS NOT NULL` to keep pasted links out of a
    profile's backlog re-entry. Rekeying an on-demand row would quietly enrol every link
    he has ever pasted into the automated runs."""
    jid = db.create_job(conn, title="Head of AI", company="Acme", location="London",
                        source="ondemand", apply_url="https://x/1", description="d")
    conn.execute("UPDATE jobs SET country_norm = 'gb' WHERE id = ?", (jid,))
    conn.commit()
    merge_duplicate_jobs(conn)
    key = conn.execute("SELECT dedupe_key FROM jobs WHERE id = ?", (jid,)).fetchone()
    assert key["dedupe_key"] is None
    assert db.list_jobs_by_state(conn, "new") == []


def test_two_pasted_links_for_one_ad_still_merge(conn):
    """He pasted the Reka role twice and the two rows differed only by "London, UK"
    against "London". They carry no dedupe key, so they are grouped on the signature
    computed from their own columns rather than on anything stored."""
    first = db.create_job(conn, title="Member of Technical Staff", company="Reka",
                          location="London, UK", source="ondemand",
                          apply_url="https://x/1", description="d")
    second = db.create_job(conn, title="Member of Technical Staff", company="Reka",
                           location="London", source="ondemand",
                           apply_url="https://x/2", description="d")
    for jid in (first, second):
        conn.execute("UPDATE jobs SET country_norm = 'gb' WHERE id = ?", (jid,))
    conn.commit()
    merge_duplicate_jobs(conn)
    assert [r["id"] for r in conn.execute("SELECT id FROM jobs")] == [first]


def test_a_job_no_run_could_place_groups_on_the_empty_country(conn):
    """normalise_location returns None when nothing names a place. Two such rows for the
    same role are still one job; they must not each become their own singleton group."""
    a = _job(conn, key="acme|head of ai|remote", location="Remote", country=None,
             country_norm=None)
    b = _job(conn, key="acme|head of ai|anywhere", location="Anywhere", country=None,
             country_norm=None, source="reed")
    merge_duplicate_jobs(conn)
    assert [r["id"] for r in conn.execute("SELECT id FROM jobs")] == [a]
    assert b not in [r["id"] for r in conn.execute("SELECT id FROM jobs")]


def test_merging_twice_changes_nothing_the_second_time(conn):
    _job(conn, key="acme|head of ai|london")
    _job(conn, key="acme|head of ai|london uk", source="reed")
    merge_duplicate_jobs(conn)
    again = merge_duplicate_jobs(conn)
    assert again == {"groups": 0, "removed": 0, "repointed_applications": 0,
                     "repointed_analyses": 0, "rekeyed": 0}


def test_a_row_no_one_could_place_joins_the_one_country_its_twin_names(conn):
    """`normalise_location` reads countries, not cities: "London" alone yields no
    country at all, because the module is deliberately a token matcher and not a
    geocoder. So the ad he pasted as "London, UK" and the one he pasted as "London"
    grouped apart, which is how the same Reka role ended up on the Scored list twice,
    one row applied to and one still offering a pack.

    An unplaceable row joins a known country only when there is exactly one to join.
    """
    placed = _job(conn, key=None, company="Reka", title="Member of Technical Staff",
                  location="London, UK", country="gb", country_norm="gb",
                  source="ondemand")
    unplaced = _job(conn, key=None, company="Reka", title="Member of Technical Staff",
                    location="London", country=None, country_norm=None,
                    source="ondemand")
    merge_duplicate_jobs(conn)
    assert [r["id"] for r in conn.execute("SELECT id FROM jobs")] == [placed]
    assert unplaced not in [r["id"] for r in conn.execute("SELECT id FROM jobs")]


def test_an_unplaceable_row_stays_put_when_two_countries_could_claim_it(conn):
    """Guessing between them would silently merge a London role into a Madrid one, which
    picks the wrong master CV and the wrong phone number. Two candidates means leave it
    alone."""
    london = _job(conn, key="acme|head of ai|london", country="gb", country_norm="gb")
    madrid = _job(conn, key="acme|head of ai|madrid", location="Madrid", country="es",
                  country_norm="es", source="reed")
    nowhere = _job(conn, key="acme|head of ai|remote", location="Remote", country=None,
                   country_norm=None, source="hn")
    merge_duplicate_jobs(conn)
    assert {r["id"] for r in conn.execute("SELECT id FROM jobs")} == {london, madrid, nowhere}
