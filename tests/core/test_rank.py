import json

import pytest
from jobagent.core.rank import rank_job

PROFILE = {"queries_json": json.dumps(["head of ai", "robotics", "slam"]),
           "min_salary": 100000, "remote_only": 1}


def _job(**over):
    base = {"title": "", "company": "", "description": "", "salary_min": None,
            "salary_max": None, "salary_disclosed": 0, "remote_policy": "unclear"}
    base.update(over)
    return base


def test_a_title_match_beats_a_description_match_beats_nothing():
    lead = rank_job(_job(title="Head of AI"), PROFILE)[0]
    body = rank_job(_job(title="Multi-Media Producer",
                         description="you will report to the Head of AI"), PROFILE)[0]
    none = rank_job(_job(title="Multi-Media Producer"), PROFILE)[0]
    assert lead > body > none


def test_the_ranking_puts_the_right_job_above_the_arbitrary_one():
    # The concrete failure this exists to prevent: with 900 jobs fetched and a budget of
    # 25, taking them in fetch order analysed "Multi-Media Producer" and never reached
    # the robotics director role sitting further down the list.
    good = rank_job(_job(title="Director of Robotics", remote_policy="remote",
                         salary_disclosed=1, salary_max=150000), PROFILE)[0]
    bad = rank_job(_job(title="Multi-Media Producer", company="K3 Advisory Group"),
                   PROFILE)[0]
    assert good > bad


def test_junior_titles_are_pushed_down_hard():
    senior = rank_job(_job(title="Head of AI"), PROFILE)[0]
    junior = rank_job(_job(title="Junior Robotics Intern"), PROFILE)[0]
    assert junior < senior


@pytest.mark.parametrize("top,expect_penalty", [(150000, False), (60000, True)])
def test_a_low_advertised_salary_costs_points_but_never_excludes(top, expect_penalty):
    # It used to be a hard filter, which discarded 276 jobs in one run for naming a number
    # while every ad that named none went through untouched.
    scored, why = rank_job(_job(title="Head of AI", salary_disclosed=1, salary_max=top),
                           PROFILE)
    assert scored > 0, "a low salary must never zero a genuine title match"
    assert any("floor" in w for w in why)
    if expect_penalty:
        higher = rank_job(_job(title="Head of AI", salary_disclosed=1,
                               salary_max=150000), PROFILE)[0]
        assert scored < higher


def test_silence_about_salary_is_neutral_not_rewarded():
    quiet = rank_job(_job(title="Head of AI"), PROFILE)[0]
    generous = rank_job(_job(title="Head of AI", salary_disclosed=1,
                             salary_max=150000), PROFILE)[0]
    stingy = rank_job(_job(title="Head of AI", salary_disclosed=1,
                           salary_max=50000), PROFILE)[0]
    assert stingy < quiet < generous


def test_every_signal_that_fires_explains_itself():
    scored, why = rank_job(_job(title="Head of AI", company="Acme Recruitment",
                                remote_policy="onsite", salary_disclosed=1,
                                salary_max=40000), PROFILE)
    joined = " ".join(why)
    assert "title matches" in joined and "onsite" in joined and "agency" in joined


def test_a_row_with_nothing_in_it_scores_without_crashing():
    assert rank_job({}, PROFILE) == (0, ["no salary given"])


def test_recency_only_helps_and_decays():
    fresh = rank_job(_job(title="Head of AI"), PROFILE, age_days=0)[0]
    old = rank_job(_job(title="Head of AI"), PROFILE, age_days=40)[0]
    none = rank_job(_job(title="Head of AI"), PROFILE)[0]
    assert fresh > old and old == none


def test_a_profile_with_no_queries_does_not_explode():
    assert rank_job(_job(title="Head of AI"), {"queries_json": "[]"})[0] >= 0
    assert rank_job(_job(title="Head of AI"), {})[0] >= 0
