import json

import pytest
from fastapi.testclient import TestClient
from jobagent import db as dbmod
from jobagent.web.app import create_app


@pytest.fixture
def env(tmp_path):
    app = create_app(tmp_path / "t.db", tmp_path / "out")
    conn = dbmod.connect(tmp_path / "t.db")
    pid = dbmod.create_profile(conn, name="p", queries_json='["head of ai"]')
    return TestClient(app), conn, pid


def _job(conn, title, *, state="new", rank=None, company="Acme", pid=None):
    jid, _ = dbmod.upsert_job(conn, dedupe_key=title, title=title, company=company,
                              location="London", source="adzuna", apply_url="https://x",
                              description="ad text", profile_id=pid)
    dbmod.set_job_state(conn, jid, state, "salary below minimum" if state == "filtered" else None)
    if rank is not None:
        dbmod.set_job_rank(conn, jid, rank, ["title matches 'head of ai'"])
    return jid


def test_the_browse_list_shows_what_the_queue_never_did(env):
    # 34 of 952 jobs reached a score; the rest were filtered or never analysed and were
    # invisible in every view. This endpoint is the one that shows them.
    client, conn, pid = env
    _job(conn, "Head of AI", state="analyzed", rank=80, pid=pid)
    _job(conn, "Robotics Lead", state="filtered", rank=55, pid=pid)
    _job(conn, "Never reached", state="new", rank=20, pid=pid)

    body = client.get("/api/jobs/all").json()
    assert body["total"] == 3
    assert [j["title"] for j in body["jobs"]] == ["Head of AI", "Robotics Lead", "Never reached"]
    assert [j["job_state"] for j in body["jobs"]] == ["analyzed", "filtered", "new"]
    assert body["jobs"][1]["filtered_reason"] == "salary below minimum"


def test_rows_are_ordered_by_rank_with_unranked_last(env):
    client, conn, pid = env
    _job(conn, "low", rank=10, pid=pid)
    _job(conn, "high", rank=90, pid=pid)
    _job(conn, "unranked", pid=pid)  # predates ranking: must not float to the top
    assert [j["title"] for j in client.get("/api/jobs/all").json()["jobs"]] == \
        ["high", "low", "unranked"]


def test_filters_by_state_and_free_text(env):
    client, conn, pid = env
    _job(conn, "Head of AI", state="new", rank=80, pid=pid)
    _job(conn, "Robotics Lead", state="filtered", rank=70, pid=pid)

    assert client.get("/api/jobs/all?state=filtered").json()["total"] == 1
    assert client.get("/api/jobs/all?q=robot").json()["jobs"][0]["title"] == "Robotics Lead"
    assert client.get("/api/jobs/all?q=nothing-matches").json()["total"] == 0


def test_paging_reports_the_full_total_not_the_page_size(env):
    client, conn, pid = env
    for i in range(5):
        _job(conn, f"job {i}", rank=i, pid=pid)
    body = client.get("/api/jobs/all?limit=2").json()
    assert len(body["jobs"]) == 2 and body["total"] == 5


def test_the_payload_stays_small(env):
    # raw_json is routinely 20kB per row and is useless here; the description is trimmed.
    client, conn, pid = env
    jid, _ = dbmod.upsert_job(conn, dedupe_key="k", title="Head of AI", company="Acme",
                              location="London", source="adzuna", apply_url="https://x",
                              description="x" * 5000, raw_json=json.dumps({"big": "y" * 5000}),
                              profile_id=pid)
    row = client.get("/api/jobs/all").json()["jobs"][0]
    assert "raw_json" not in row
    assert len(row["description"]) <= 400


def test_scoring_one_job_by_hand_is_refused_when_it_has_no_ad_text(env, monkeypatch):
    client, conn, pid = env
    jid, _ = dbmod.upsert_job(conn, dedupe_key="k", title="T", company="C", location="L",
                              source="adzuna", apply_url="", description="", profile_id=pid)
    assert client.post(f"/api/jobs/{jid}/score").status_code == 400
    assert client.post("/api/jobs/9999/score").status_code == 404


def _placed(conn, title, *, location, country=None, remote="unclear",
            employment="unclear", salary=None, pid=None):
    from jobagent.core.place import city_key, normalise_location
    jid, _ = dbmod.upsert_job(conn, dedupe_key=title, title=title, company="Acme",
                              location=location, source="adzuna", apply_url="https://x",
                              description="ad", country=country, remote_policy=remote,
                              employment_type=employment,
                              salary_min=salary, salary_max=salary,
                              salary_disclosed=1 if salary else 0, profile_id=pid)
    p = normalise_location(location, country)
    dbmod.set_job_place(conn, jid, p["city"], city_key(p["city"]), p["country"])
    return jid


def test_location_filtering_survives_the_many_spellings_of_one_city(env):
    # The point of normalising: these are the three ways London actually arrived in one
    # real fetch. A filter on the raw column would return one of them.
    client, conn, pid = env
    _placed(conn, "a", location="London, UK", pid=pid)
    _placed(conn, "b", location="London, ENG, GB", pid=pid)
    _placed(conn, "c", location="London", country="gb", pid=pid)
    _placed(conn, "d", location="Madrid, MD, ES", pid=pid)

    assert client.get("/api/jobs/all?city=london").json()["total"] == 3
    assert client.get("/api/jobs/all?city=madrid").json()["total"] == 1
    assert client.get("/api/jobs/all?country=gb").json()["total"] == 3
    assert client.get("/api/jobs/all?country=es").json()["total"] == 1


def test_a_country_only_ad_is_reachable_rather_than_lost(env):
    # 'España' was the commonest location string in the data: a country and no city. It
    # must not vanish behind a city filter.
    client, conn, pid = env
    _placed(conn, "spain wide", location="España", pid=pid)
    _placed(conn, "in madrid", location="Madrid, ES", pid=pid)

    assert client.get("/api/jobs/all?city=unknown").json()["total"] == 1
    assert client.get("/api/jobs/all?city=unknown").json()["jobs"][0]["title"] == "spain wide"
    assert client.get("/api/jobs/all?country=es").json()["total"] == 2


def test_remote_and_employment_filters(env):
    client, conn, pid = env
    _placed(conn, "r", location="London", remote="remote", employment="full_time", pid=pid)
    _placed(conn, "h", location="London", remote="hybrid", employment="contract", pid=pid)
    _placed(conn, "u", location="London", pid=pid)  # both unclear

    assert client.get("/api/jobs/all?remote=remote").json()["total"] == 1
    assert client.get("/api/jobs/all?remote=hybrid").json()["total"] == 1
    # 'unclear' is selectable, because it is what two thirds of real ads say.
    assert client.get("/api/jobs/all?remote=unclear").json()["total"] == 1
    assert client.get("/api/jobs/all?employment=contract").json()["total"] == 1
    assert client.get("/api/jobs/all?employment=full_time").json()["total"] == 1


def test_a_pay_floor_only_matches_ads_that_name_a_number(env):
    client, conn, pid = env
    _placed(conn, "rich", location="London", salary=150000, pid=pid)
    _placed(conn, "poor", location="London", salary=50000, pid=pid)
    _placed(conn, "silent", location="London", pid=pid)

    body = client.get("/api/jobs/all?min_salary=100000").json()
    assert [j["title"] for j in body["jobs"]] == ["rich"]
    # The silent one is excluded rather than assumed to qualify, and is still reachable
    # with the filter off.
    assert client.get("/api/jobs/all").json()["total"] == 3


def test_filters_combine(env):
    client, conn, pid = env
    _placed(conn, "match", location="London", remote="remote", salary=150000, pid=pid)
    _placed(conn, "wrong city", location="Madrid, ES", remote="remote", salary=150000, pid=pid)
    _placed(conn, "wrong remote", location="London", remote="onsite", salary=150000, pid=pid)

    body = client.get("/api/jobs/all?city=london&remote=remote&min_salary=100000").json()
    assert [j["title"] for j in body["jobs"]] == ["match"]


def test_facets_offer_only_options_the_data_actually_has(env):
    client, conn, pid = env
    _placed(conn, "a", location="London, UK", remote="remote", pid=pid)
    _placed(conn, "b", location="London, ENG, GB", remote="remote", pid=pid)
    _placed(conn, "c", location="España", pid=pid)

    f = client.get("/api/jobs/facets").json()
    cities = {c["value"]: c for c in f["cities"]}
    assert cities["london"]["count"] == 2 and cities["london"]["label"] == "London"
    assert cities["unknown"]["count"] == 1
    assert {r["value"]: r["count"] for r in f["remote"]} == {"remote": 2, "unclear": 1}


def test_a_day_rate_is_not_mistaken_for_an_annual_salary(env):
    # Adapters record the number an ad showed but never its period, so 450 in the salary
    # column is a day rate. Compared raw against an annual floor it read as "about 0% of
    # the floor" and was excluded by the salary filter, which silently removed every
    # contract role: the one kind he explicitly wanted to be able to filter for.
    client, conn, pid = env
    _placed(conn, "day rate contract", location="London", salary=450, pid=pid)   # ~99k
    _placed(conn, "hourly", location="London", salary=17, pid=pid)               # ~30k
    _placed(conn, "annual", location="London", salary=120000, pid=pid)
    _placed(conn, "low annual", location="London", salary=40000, pid=pid)

    got = {j["title"] for j in client.get("/api/jobs/all?min_salary=90000").json()["jobs"]}
    assert got == {"day rate contract", "annual"}


def test_the_sql_and_python_salary_conversions_cannot_drift(env):
    # The floor is applied twice: in SQL for the filter, and in Python for the rank
    # explanation. Two copies of the same rule is a bug waiting to happen, so this pins
    # them to each other rather than to a hard-coded expectation.
    from jobagent import db as d
    from jobagent.core import rank
    assert (d._HOUR_CEIL, d._DAY_CEIL, d._HOURS, d._DAYS) == (
        rank.HOUR_RATE_CEILING, rank.DAY_RATE_CEILING,
        rank.WORKING_HOURS, rank.WORKING_DAYS)

    client, conn, pid = env
    for amount in (17, 199, 200, 450, 4999, 5000, 120000):
        _placed(conn, f"j{amount}", location="London", salary=amount, pid=pid)
    floor = 90000
    from_sql = {j["title"] for j in
                client.get(f"/api/jobs/all?min_salary={floor}").json()["jobs"]}
    from_py = {f"j{a}" for a in (17, 199, 200, 450, 4999, 5000, 120000)
               if rank.annualise(a)[0] >= floor}
    assert from_sql == from_py


def test_choosing_a_country_narrows_the_city_list(env):
    # Without this the dropdown offered all 261 cities whatever the country, so reaching
    # Barcelona meant scrolling past every British town, and gb+Barcelona was a pair that
    # could only ever return nothing.
    client, conn, pid = env
    _placed(conn, "a", location="London, UK", pid=pid)
    _placed(conn, "b", location="Bristol, ENG, GB", pid=pid)
    _placed(conn, "c", location="Barcelona, ES", pid=pid)
    _placed(conn, "d", location="Madrid, ES", pid=pid)

    gb = [c["label"] for c in client.get("/api/jobs/facets?country=gb").json()["cities"]]
    es = [c["label"] for c in client.get("/api/jobs/facets?country=es").json()["cities"]]
    every = [c["label"] for c in client.get("/api/jobs/facets").json()["cities"]]

    assert gb == ["Bristol", "London"]
    assert es == ["Barcelona", "Madrid"]
    assert set(every) == {"Bristol", "London", "Barcelona", "Madrid"}


def test_both_location_lists_are_alphabetical(env):
    client, conn, pid = env
    # Deliberately inserted out of order, and with the busiest city last, so sorting by
    # count and sorting by name give different answers.
    for name, n in [("Valencia", 1), ("Aberdeen", 1), ("Madrid", 5)]:
        for i in range(n):
            _placed(conn, f"{name}{i}", location=f"{name}, ES", pid=pid)
    _placed(conn, "spainwide", location="España", pid=pid)

    cities = [c["label"] for c in client.get("/api/jobs/facets").json()["cities"]]
    # Alphabetical, with the not-a-place bucket pinned to the end however it sorts.
    assert cities == ["Aberdeen", "Madrid", "Valencia", "Country only"]

    _placed(conn, "usjob", location="Austin, US", pid=pid)
    _placed(conn, "nowhere", location="", pid=pid)  # names no country at all
    countries = [c["value"] for c in client.get("/api/jobs/facets").json()["countries"]]
    assert countries == ["es", "us", "unknown"]


def test_accented_city_names_sort_as_their_plain_letters(env):
    # Sorting on the display label put "Álava" after "Zaragoza", because the accented
    # character outranks every plain letter in code-point order.
    client, conn, pid = env
    for name in ("Zaragoza", "Álava", "Bilbao"):
        _placed(conn, name, location=f"{name}, ES", pid=pid)
    assert [c["label"] for c in client.get("/api/jobs/facets").json()["cities"]] == \
        ["Álava", "Bilbao", "Zaragoza"]


def test_a_country_only_scope_still_offers_its_own_bucket(env):
    client, conn, pid = env
    _placed(conn, "spainwide", location="España", pid=pid)
    _placed(conn, "inmadrid", location="Madrid, ES", pid=pid)
    cities = client.get("/api/jobs/facets?country=unknown").json()["cities"]
    # 'España' names a country, so it is not country-unknown; nothing should match here.
    assert cities == []
    scoped = [c["label"] for c in client.get("/api/jobs/facets?country=es").json()["cities"]]
    assert scoped == ["Madrid", "Country only"]


def test_the_browse_list_says_which_jobs_already_have_an_application(env):
    client, conn, pid = env
    sent = _job(conn, "Sent one", state="analyzed", rank=90, pid=pid)
    _job(conn, "Untouched", state="analyzed", rank=50, pid=pid)
    old = dbmod.create_application(conn, sent, "failed")
    dbmod.create_application(conn, sent, "applied")          # the latest one counts
    jobs = {j["title"]: j for j in client.get("/api/jobs/all").json()["jobs"]}
    assert jobs["Sent one"]["application_status"] == "applied"
    assert jobs["Sent one"]["application_id"] != old
    assert jobs["Untouched"]["application_status"] is None


def test_home_is_one_request(env):
    client, conn, pid = env
    a = _job(conn, "To review", state="analyzed", rank=90, pid=pid)
    b = _job(conn, "Sent", state="analyzed", rank=80, pid=pid)
    c = _job(conn, "Writing", state="analyzed", rank=70, pid=pid)
    _job(conn, "Filtered", state="filtered", rank=10, pid=pid)
    dbmod.create_application(conn, a, "ready")
    dbmod.create_application(conn, b, "applied")
    dbmod.create_application(conn, c, "generating")
    home = client.get("/api/home").json()
    assert home["counts"] == {"found": 4, "matched": 0, "to_review": 1, "sent": 1, "interviews": 0}
    assert [r["title"] for r in home["review"]] == ["To review"]
    assert [r["title"] for r in home["busy"]] == ["Writing"]
