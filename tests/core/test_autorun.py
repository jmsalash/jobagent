import json
import pytest
from jobagent import db
from jobagent.core import autorun as mod
from jobagent.core.analyze import JobAnalysis
from jobagent.core.autorun import run_profile
from jobagent.core.score import FitScore
from jobagent.cv import masters
from jobagent.ingest.base import AdapterSkip, RawJob

MASTER_PARAS = ["AI & DATA LEADER", "Profile: leadership.", "Core Skills: Python"]


def rawjob(**kw):
    base = dict(title="Head of AI", company="Acme", location="London",
                description="Lead AI. " * 30, apply_url="https://x/1", source="fake",
                country="gb", remote_hint="remote")
    base.update(kw)
    return RawJob(**base)


@pytest.fixture
def env(tmp_path, make_docx, monkeypatch):
    cvdir = tmp_path / "CV"
    cvdir.mkdir()
    made = make_docx("cv-template.docx", MASTER_PARAS)
    made.rename(cvdir / made.name)
    monkeypatch.setattr(masters, "MASTERS_DIR", cvdir)
    conn = db.connect(tmp_path / "t.db")
    out = tmp_path / "output"
    out.mkdir()
    return conn, out


def _patch(monkeypatch, jobs, score=85):
    async def fake_fetch_all(profile, conn):
        return jobs, {"fake": {"fetched": len(jobs), "new": len(jobs)}}, []
    async def fake_analyze(ad, model=None):
        return JobAnalysis(title="Head of AI", company="Acme", country="United Kingdom",
                           remote_policy="remote", role_family="ai_leader",
                           salary_disclosed=True, salary_min=100000, salary_max=120000)
    async def fake_score(a, m, preferences=None, evidence=None, model=None):
        return FitScore(score=score, recommendation="apply", rationale="r")
    monkeypatch.setattr(mod, "_fetch_all", fake_fetch_all)
    monkeypatch.setattr(mod, "analyze", fake_analyze)
    monkeypatch.setattr(mod, "score_fit", fake_score)


async def test_high_scorer_ends_analyzed_with_no_pack(env, monkeypatch):
    # A run scores every survivor and stops: no application row, no pack, no
    # queue entry, regardless of how high the score is. Generating a pack is
    # now the user's decision on the Scored screen, not the scorer's.
    conn, out = env
    pid = db.create_profile(conn, name="p1", queries_json='["head of ai"]')
    _patch(monkeypatch, [rawjob()])
    run_id = await run_profile(pid, conn, out)
    run = db.list_runs(conn, pid)[0]
    assert run["finished"] is not None
    counts = json.loads(run["counts_json"])
    assert counts["_totals"] == {"filtered": 0, "analyzed": 1, "scored": 1,
                                 "skipped_over_budget": 0}
    job = conn.execute("SELECT * FROM jobs WHERE dedupe_key IS NOT NULL").fetchone()
    assert job["job_state"] == "analyzed"
    assert conn.execute("SELECT COUNT(*) c FROM applications").fetchone()["c"] == 0


async def test_post_filtered_job_counts_as_analyzed_but_not_scored(env, monkeypatch):
    # The run log's job is to explain where the jobs went. A job the post-filter drops
    # after the ad's real terms are known still cost a model call, so it is "analyzed";
    # it never got a score, so it is not "scored". Counting both at the end made the two
    # numbers identical and hid that gap entirely.
    conn, out = env
    pid = db.create_profile(conn, name="pf", queries_json='["x"]')
    _patch(monkeypatch, [rawjob()])
    monkeypatch.setattr(mod, "post_filter", lambda analysis, profile: "remote policy")
    await run_profile(pid, conn, out)
    counts = json.loads(db.list_runs(conn, pid)[0]["counts_json"])
    assert counts["_totals"] == {"filtered": 1, "analyzed": 1, "scored": 0,
                                 "skipped_over_budget": 0}


async def test_low_scorer_stays_analyzed(env, monkeypatch):
    # fit_threshold only highlights/sorts the Scored list now; a low score
    # lands in the same place as a high one, "analyzed" with no pack.
    conn, out = env
    pid = db.create_profile(conn, name="p2", queries_json='["x"]', fit_threshold=70)
    _patch(monkeypatch, [rawjob()], score=55)
    await run_profile(pid, conn, out)
    job = conn.execute("SELECT job_state FROM jobs WHERE dedupe_key IS NOT NULL").fetchone()
    assert job["job_state"] == "analyzed"
    assert conn.execute("SELECT COUNT(*) c FROM applications").fetchone()["c"] == 0


async def test_pre_filter_blocks_before_ai(env, monkeypatch):
    conn, out = env
    pid = db.create_profile(conn, name="p3", queries_json='["x"]', salary_disclosed_only=1)
    called = []
    _patch(monkeypatch, [rawjob(salary_disclosed=False)])
    async def spy_analyze(ad, model=None):
        called.append(1)
        return JobAnalysis()
    monkeypatch.setattr(mod, "analyze", spy_analyze)
    await run_profile(pid, conn, out)
    assert called == []
    job = conn.execute("SELECT job_state, filtered_reason FROM jobs WHERE dedupe_key IS NOT NULL").fetchone()
    assert job["job_state"] == "filtered" and "salary" in job["filtered_reason"]


async def test_max_analyze_cap(env, monkeypatch):
    conn, out = env
    pid = db.create_profile(conn, name="p4", queries_json='["x"]', max_analyze=1)
    jobs = [rawjob(apply_url=f"https://x/{i}", title=f"Head of AI {i}") for i in range(3)]
    _patch(monkeypatch, jobs)
    await run_profile(pid, conn, out)
    states = [r["job_state"] for r in conn.execute(
        "SELECT job_state FROM jobs WHERE dedupe_key IS NOT NULL ORDER BY id")]
    assert states.count("analyzed") == 1 and states.count("new") == 2


async def test_dedupe_across_runs(env, monkeypatch):
    conn, out = env
    pid = db.create_profile(conn, name="p5", queries_json='["x"]')
    _patch(monkeypatch, [rawjob()])
    await run_profile(pid, conn, out)
    analyze_calls = []
    async def spy_analyze(ad, model=None):
        analyze_calls.append(1)
        return JobAnalysis()
    monkeypatch.setattr(mod, "analyze", spy_analyze)
    await run_profile(pid, conn, out)  # same job again: linked, not re-analyzed
    assert analyze_calls == []
    assert conn.execute("SELECT COUNT(*) c FROM jobs WHERE dedupe_key IS NOT NULL").fetchone()["c"] == 1


async def test_unexpected_exception_still_finishes_run(env, monkeypatch):
    conn, out = env
    pid = db.create_profile(conn, name="p6", queries_json='["x"]')

    async def boom(profile, conn):
        raise RuntimeError("db exploded")
    monkeypatch.setattr(mod, "_fetch_all", boom)

    run_id = await run_profile(pid, conn, out)

    run = db.list_runs(conn, pid)[0]
    assert run["id"] == run_id
    assert run["finished"] is not None
    errors = json.loads(run["errors_json"])
    assert any("run aborted" in e and "db exploded" in e for e in errors)


async def test_stranded_jobs_reenter_pipeline_on_later_run(env, monkeypatch):
    conn, out = env
    pid = db.create_profile(conn, name="p7", queries_json='["x"]', max_analyze=1)
    jobs = [rawjob(apply_url=f"https://x/{i}", title=f"Head of AI {i}") for i in range(3)]
    _patch(monkeypatch, jobs)
    await run_profile(pid, conn, out)
    states = [r["job_state"] for r in conn.execute(
        "SELECT job_state FROM jobs WHERE dedupe_key IS NOT NULL ORDER BY id")]
    assert states.count("new") == 2  # 2 jobs stranded by the max_analyze cap

    async def fake_fetch_none(profile, conn):
        return [], {}, []
    monkeypatch.setattr(mod, "_fetch_all", fake_fetch_none)
    await run_profile(pid, conn, out)  # no new jobs fetched this time

    states2 = [r["job_state"] for r in conn.execute(
        "SELECT job_state FROM jobs WHERE dedupe_key IS NOT NULL ORDER BY id")]
    assert states2.count("new") == 1  # one stranded job re-entered and progressed
    assert states2.count("analyzed") == 2  # original analyzed job + the newly analyzed one


async def test_backlog_reentry_is_profile_scoped(env, monkeypatch):
    conn, out = env
    pid_a = db.create_profile(conn, name="pA", queries_json='["x"]', max_analyze=1)
    pid_b = db.create_profile(conn, name="pB", queries_json='["x"]', max_analyze=1)

    # Profile A strands a job (2 fetched, cap 1 -> 1 stays 'new').
    jobs_a = [rawjob(apply_url=f"https://a/{i}", title=f"Head of AI A{i}") for i in range(2)]
    _patch(monkeypatch, jobs_a)
    await run_profile(pid_a, conn, out)
    stranded_a = conn.execute(
        "SELECT id FROM jobs WHERE job_state = 'new' AND profile_id = ?", (pid_a,)).fetchone()
    assert stranded_a is not None

    # Profile B strands its own job.
    jobs_b = [rawjob(apply_url=f"https://b/{i}", title=f"Head of AI B{i}") for i in range(2)]
    _patch(monkeypatch, jobs_b)
    await run_profile(pid_b, conn, out)
    stranded_b = conn.execute(
        "SELECT id FROM jobs WHERE job_state = 'new' AND profile_id = ?", (pid_b,)).fetchone()
    assert stranded_b is not None

    # A later run of profile A must not touch profile B's stranded job.
    async def fake_fetch_none(profile, conn):
        return [], {}, []
    monkeypatch.setattr(mod, "_fetch_all", fake_fetch_none)
    await run_profile(pid_a, conn, out)

    row_b = conn.execute("SELECT job_state FROM jobs WHERE id = ?", (stranded_b["id"],)).fetchone()
    assert row_b["job_state"] == "new"  # profile B's stranded job untouched by A's run

    # Profile B's later run picks up its own stranded job.
    await run_profile(pid_b, conn, out)
    row_b2 = conn.execute("SELECT job_state FROM jobs WHERE id = ?", (stranded_b["id"],)).fetchone()
    assert row_b2["job_state"] != "new"


def test_sanitize_redacts_query_string_secrets():
    msg = ("adzuna: Client error '401 Unauthorized' for url "
          "'https://api.adzuna.com/v1/api/jobs/gb/search/1?app_id=myid&app_key=secretkey123"
          "&what=ai&results_per_page=50'")
    out = mod._sanitize(msg)
    assert "secretkey123" not in out
    assert "myid" not in out
    assert "app_id=***" in out and "app_key=***" in out


def test_sanitize_redacts_token_shid_and_api_key_case_insensitive():
    assert mod._sanitize("x?TOKEN=abc123&other=1") == "x?TOKEN=***&other=1"
    assert mod._sanitize("x?shid=deadbeef") == "x?shid=***"
    assert mod._sanitize("x?api_key=zzz") == "x?api_key=***"
    assert mod._sanitize("no secrets here") == "no secrets here"


async def test_ondemand_job_never_swept_or_reanalyzed(env, monkeypatch):
    conn, out = env
    # Simulate an on-demand job (POST /api/packs -> db.create_job): job_state 'new',
    # dedupe_key NULL. A profile's automated run must never sweep this into the
    # backlog and re-run analyze/score on it.
    ondemand_id = db.create_job(conn, title="(queued)", company="", location="",
                                source="ondemand", apply_url="", description="")

    pid = db.create_profile(conn, name="p9", queries_json='["x"]')
    _patch(monkeypatch, [])  # no freshly-fetched jobs this run

    analyze_calls = []
    async def spy_analyze(ad, model=None):
        analyze_calls.append(ad)
        return JobAnalysis()
    monkeypatch.setattr(mod, "analyze", spy_analyze)

    await run_profile(pid, conn, out)

    assert analyze_calls == []  # the on-demand job was never analyzed
    row = conn.execute("SELECT job_state FROM jobs WHERE id=?", (ondemand_id,)).fetchone()
    assert row["job_state"] == "new"  # untouched


async def test_fetch_all_adapter_skip_records_reason_and_continues(env, monkeypatch):
    conn, _out = env

    async def skip_adapter(crit):
        raise AdapterSkip("skip_src: not configured")

    ok_calls = []
    async def ok_adapter(crit):
        ok_calls.append(crit)
        return [rawjob(source="ok_src")]

    monkeypatch.setattr(mod, "ADAPTERS", {"skip_src": skip_adapter, "ok_src": ok_adapter})
    profile = {"queries_json": '["x"]', "countries_json": '["gb"]', "sources_json": "[]"}

    jobs, counts, errors = await mod._fetch_all(profile, conn)

    assert counts["skip_src"]["skipped"] == "skip_src: not configured"
    assert len(ok_calls) == 1  # the other adapter still ran
    assert len(jobs) == 1
    assert errors == []


async def test_fetch_all_adapter_error_records_error_and_continues(env, monkeypatch):
    conn, _out = env

    async def bad_adapter(crit):
        raise RuntimeError("boom")

    async def ok_adapter(crit):
        return [rawjob(source="ok_src")]

    monkeypatch.setattr(mod, "ADAPTERS", {"bad_src": bad_adapter, "ok_src": ok_adapter})
    profile = {"queries_json": '["x"]', "countries_json": '["gb"]', "sources_json": "[]"}

    jobs, counts, errors = await mod._fetch_all(profile, conn)

    assert any("bad_src: boom" in e for e in errors)
    assert len(jobs) == 1  # ok_src still contributed jobs


async def test_fetch_all_is_one_search_over_all_countries(env, monkeypatch):
    # Each site is asked once per role with the whole country list, never once per
    # (role, country): the countries are one search, and "eu" opens up.
    conn, _out = env
    calls = []

    async def adapter(crit):
        calls.append((crit.query, tuple(crit.places())))
        return [rawjob(source="src")] if crit.query == "q1" else []

    monkeypatch.setattr(mod, "ADAPTERS", {"src": adapter})
    profile = {"queries_json": '["q1", "q2"]', "countries_json": '["eu", "gb", "es"]',
              "sources_json": '["src"]'}

    jobs, counts, errors = await mod._fetch_all(profile, conn)

    assert [q for q, _ in calls] == ["q1", "q2"]
    places = calls[0][1]
    assert "gb" in places and "de" in places and places.count("es") == 1
    assert len(jobs) == 1 and errors == []


async def test_fetch_all_unknown_source_records_error(env, monkeypatch):
    conn, _out = env
    monkeypatch.setattr(mod, "ADAPTERS", {})
    profile = {"queries_json": '["x"]', "countries_json": '["gb"]', "sources_json": '["ghost"]'}

    jobs, counts, errors = await mod._fetch_all(profile, conn)

    assert any("ghost" in e and "unknown adapter" in e for e in errors)
    assert jobs == []


async def test_run_passes_preferences_to_scorer(env, monkeypatch):
    conn, out = env
    db.add_preference(conn, "Rejected 'Z' at W: agency posting")
    pid = db.create_profile(conn, name="p-prefs", queries_json='["x"]')
    _patch(monkeypatch, [rawjob()])
    seen = {}
    async def fake_score(a, m, preferences=None, evidence=None, model=None):
        seen["preferences"] = preferences
        return FitScore(score=85, recommendation="apply", rationale="r")
    monkeypatch.setattr(mod, "score_fit", fake_score)
    await run_profile(pid, conn, out)
    assert seen["preferences"] == ["Rejected 'Z' at W: agency posting"]


async def test_run_passes_evidence_to_scorer(env, monkeypatch):
    conn, out = env
    db.add_evidence(conn, "ROS/Gazebo and CARLA/IsaacSim simulation experience")
    pid = db.create_profile(conn, name="p-evidence", queries_json='["x"]')
    _patch(monkeypatch, [rawjob()])
    seen = {}
    async def fake_score(a, m, preferences=None, evidence=None, model=None):
        seen["score_evidence"] = evidence
        return FitScore(score=85, recommendation="apply", rationale="r")
    monkeypatch.setattr(mod, "score_fit", fake_score)
    await run_profile(pid, conn, out)
    expected = ["ROS/Gazebo and CARLA/IsaacSim simulation experience"]
    assert seen["score_evidence"] == expected


async def test_the_analyse_budget_goes_to_the_best_ranked_jobs_not_the_first_fetched(
        env, monkeypatch):
    # The whole point of ranking. With hundreds fetched and a budget of a couple of dozen,
    # taking survivors in fetch order meant the jobs that got a model call were chosen by
    # whichever API answered first: a real run analysed "Multi-Media Producer" and never
    # reached the robotics director role further down the list.
    conn, out = env
    pid = db.create_profile(conn, name="p", queries_json='["head of ai"]', max_analyze=2)
    fetched = [rawjob(title="Multi-Media Producer", apply_url="https://x/a"),
               rawjob(title="Junior AI Intern", apply_url="https://x/b"),
               rawjob(title="Head of AI", apply_url="https://x/c"),
               rawjob(title="Head of AI Platform", apply_url="https://x/d")]
    _patch(monkeypatch, fetched)

    analysed: list[str] = []
    real_analyze = mod.analyze

    async def spy(ad_text, model=None):
        analysed.append(ad_text)
        return await real_analyze(ad_text)
    monkeypatch.setattr(mod, "analyze", spy)

    await run_profile(pid, conn, out)

    titles = {r["title"]: r["job_state"] for r in db.list_all_jobs(conn)[0]}
    assert titles["Head of AI"] == "analyzed"
    assert titles["Head of AI Platform"] == "analyzed"
    # The two that a fetch-ordered run would have burned the budget on are untouched,
    # still 'new', and still reachable from the browse list.
    assert titles["Multi-Media Producer"] == "new"
    assert titles["Junior AI Intern"] == "new"
    assert len(analysed) == 2


async def test_every_job_is_ranked_even_when_it_is_filtered_or_never_analysed(env, monkeypatch):
    # A score on every row is what makes the discarded ones browsable in a useful order.
    conn, out = env
    pid = db.create_profile(conn, name="p", queries_json='["head of ai"]', max_analyze=1,
                            remote_only=1)
    _patch(monkeypatch, [rawjob(title="Head of AI", apply_url="https://x/a"),
                         rawjob(title="Head of AI Two", apply_url="https://x/b"),
                         rawjob(title="Onsite Head of AI", remote_hint="onsite",
                                apply_url="https://x/c")])
    await run_profile(pid, conn, out)

    rows, _ = db.list_all_jobs(conn)
    assert all(r["rank_score"] is not None for r in rows), \
        "a row with no rank sorts to the bottom of the browse list for good"
    by_title = {r["title"]: r for r in rows}
    assert by_title["Onsite Head of AI"]["job_state"] == "filtered"
    assert json.loads(by_title["Onsite Head of AI"]["rank_why"]), "the rank must explain itself"

    totals = json.loads(db.list_runs(conn, pid)[0]["counts_json"])["_totals"]
    assert totals["skipped_over_budget"] == 1, "the run must say what it did not reach"


async def test_two_sources_spelling_one_place_differently_make_one_job(env, monkeypatch):
    """The duplicate he kept seeing on the Scored screen.

    Adzuna said "London" and Reed said "London, UK" for the same ad, and because the
    dedupe key carried the raw location string the run stored both, scored both, and
    offered him a pack on each. Keying on the normalised country instead collapses them.
    """
    conn, out = env
    pid = db.create_profile(conn, name="dupe", queries_json='["x"]')
    _patch(monkeypatch, [rawjob(location="London", source="adzuna"),
                         rawjob(location="London, UK", source="reed",
                                apply_url="https://x/2")])
    await run_profile(pid, conn, out)
    rows = conn.execute("SELECT id FROM jobs WHERE dedupe_key IS NOT NULL").fetchall()
    assert len(rows) == 1


async def test_the_same_role_in_two_countries_stays_two_jobs(env, monkeypatch):
    """Not every repeated title is a duplicate. `pick_region` chooses the UK master CV
    or the EU one by country, so a role posted in London and in Madrid needs two packs
    with two phone numbers, and must survive as two rows."""
    conn, out = env
    pid = db.create_profile(conn, name="two-countries", queries_json='["x"]')
    _patch(monkeypatch, [rawjob(location="London", country="gb"),
                         rawjob(location="Madrid", country="es", apply_url="https://x/2")])
    await run_profile(pid, conn, out)
    rows = conn.execute("SELECT id FROM jobs WHERE dedupe_key IS NOT NULL").fetchall()
    assert len(rows) == 2


async def test_a_source_the_fetch_loop_never_registered_does_not_abort_the_run(env, monkeypatch):
    """`counts.setdefault(src, ...)["new"] = counts[src].get("new", 0) + 1` reads the key
    on the right before setdefault creates it on the left, so the setdefault protects
    nothing and an unregistered source raises KeyError. The bare `except Exception`
    around the whole run then swallows it into "run aborted", losing every job after the
    first. Any adapter that stamps a RawJob with a name other than its registry key hits
    this."""
    conn, out = env
    pid = db.create_profile(conn, name="unregistered", queries_json='["x"]')

    async def fetch_all_naming_a_different_source(profile, conn):
        return [rawjob(source="greenhouse")], {"ats": {"fetched": 1, "new": 0}}, []

    _patch(monkeypatch, [])
    monkeypatch.setattr(mod, "_fetch_all", fetch_all_naming_a_different_source)
    await run_profile(pid, conn, out)
    errors = json.loads(db.list_runs(conn, pid)[0]["errors_json"])
    assert errors == []
    counts = json.loads(db.list_runs(conn, pid)[0]["counts_json"])
    assert counts["greenhouse"]["new"] == 1


async def test_a_run_stamps_its_id_on_every_job_it_scores(env, monkeypatch):
    """Without this the Scored screen cannot answer "what did the last run find", which
    was the whole reason 71 rows in one flat list were unreadable."""
    conn, out = env
    pid = db.create_profile(conn, name="stamped", queries_json='["x"]')
    _patch(monkeypatch, [rawjob()])
    run_id = await run_profile(pid, conn, out)
    row = conn.execute("SELECT scored_run_id FROM jobs WHERE job_state = 'analyzed'").fetchone()
    assert row["scored_run_id"] == run_id


async def test_a_job_the_budget_never_reached_is_stamped_by_the_run_that_does_reach_it(env, monkeypatch):
    """A job fetched under one run can sit in the backlog until a later run has the
    budget for it. The run that surfaced it to him is the later one, not the one that
    merely stored the row."""
    conn, out = env
    pid = db.create_profile(conn, name="backlog", queries_json='["x"]', max_analyze=1)
    jobs = [rawjob(apply_url=f"https://x/{i}", title=f"Head of AI {i}") for i in range(2)]
    _patch(monkeypatch, jobs)
    first_run = await run_profile(pid, conn, out)
    db.update_profile(conn, pid, max_analyze=5)
    second_run = await run_profile(pid, conn, out)
    stamps = sorted(r["scored_run_id"] for r in conn.execute(
        "SELECT scored_run_id FROM jobs WHERE job_state = 'analyzed'"))
    assert stamps == [first_run, second_run]


async def test_a_filtered_job_carries_no_run_stamp(env, monkeypatch):
    """The stamp means "this run spent a model call and put this in front of him". A job
    the pre-filter dropped was never scored, so stamping it would put it in a run's
    bucket on the Scored screen without a score to show."""
    conn, out = env
    pid = db.create_profile(conn, name="filtered", queries_json='["x"]',
                            salary_disclosed_only=1)
    _patch(monkeypatch, [rawjob(salary_disclosed=False)])
    await run_profile(pid, conn, out)
    row = conn.execute("SELECT scored_run_id FROM jobs WHERE job_state = 'filtered'").fetchone()
    assert row["scored_run_id"] is None
