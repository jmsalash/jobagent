import json
from jobagent.core.filters import post_filter, pre_filter
from jobagent.core.analyze import JobAnalysis
from jobagent.ingest.base import RawJob


def job(**kw):
    base = dict(title="t", company="c", location="l", description="d",
                apply_url="u", source="s")
    base.update(kw)
    return RawJob(**base)


def profile(**kw):
    base = dict(min_salary=None, salary_disclosed_only=0,
                employment_types_json='["full_time","contract"]', remote_only=0)
    base.update(kw)
    return base


def test_salary_disclosed_only():
    assert pre_filter(job(), profile(salary_disclosed_only=1)) == "salary not disclosed"
    assert pre_filter(job(salary_disclosed=True, salary_min=90000),
                      profile(salary_disclosed_only=1)) is None


def test_a_low_advertised_salary_is_no_longer_a_reason_to_discard_a_job():
    # It used to be. In one real run that rule cut 276 of 324 filtered jobs, while every
    # ad that named no salary at all went through untouched, so it punished employers for
    # publishing a number rather than for paying badly. Salary is a ranking penalty now
    # (core/rank.py) and the job stays visible and scoreable.
    p = profile(min_salary=100000)
    assert pre_filter(job(salary_disclosed=True, salary_max=80000), p) is None
    assert pre_filter(job(salary_disclosed=True, salary_max=120000), p) is None
    assert pre_filter(job(), p) is None
    assert post_filter(JobAnalysis(salary_disclosed=True, salary_max=50000),
                       profile(min_salary=90000)) is None


def test_employment_type():
    p = profile(employment_types_json='["contract"]')
    assert pre_filter(job(employment_hint="full_time"), p) == "employment type excluded"
    assert pre_filter(job(employment_hint="unclear"), p) is None


def test_remote_and_location():
    assert "onsite" in pre_filter(job(remote_hint="onsite"), profile(remote_only=1))
    assert pre_filter(job(remote_hint="remote"), profile(remote_only=1)) is None
    assert "ineligible" in pre_filter(job(remote_hint="hybrid", country="us"), profile())
    assert pre_filter(job(remote_hint="hybrid", country="es"), profile()) is None
    assert pre_filter(job(remote_hint="hybrid"), profile()) is None  # unknown country passes


def test_post_filter_refines():
    p = profile(remote_only=1)
    assert "not fully remote" in post_filter(JobAnalysis(remote_policy="hybrid"), p)
    assert post_filter(JobAnalysis(remote_policy="remote"), p) is None
    assert "ineligible" in post_filter(
        JobAnalysis(remote_policy="onsite", country="United States"), profile())
