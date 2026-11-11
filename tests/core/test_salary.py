"""A salary suggestion per job: the ad's own figure, or an estimate made once."""
from jobagent.core import salary as sal
from jobagent.core.analyze import JobAnalysis


def test_an_advertised_salary_is_shown_as_it_is():
    a = JobAnalysis(salary_disclosed=True, salary_min=70000, salary_max=90000, salary_currency="EUR")
    assert sal.advertised(a) == "EUR 70k-90k"
    assert sal.advertised(JobAnalysis()) == ""


async def test_an_estimate_is_one_line_and_its_basis(monkeypatch):
    async def fake(system, prompt, model=None):
        assert "Acme Consulting" in prompt
        return {"text": "EUR 85k-105k gross a year", "basis": "Big Four senior manager band in Madrid."}
    monkeypatch.setattr(sal, "ask_json", fake)
    est = await sal.estimate(JobAnalysis(title="AI Deployment Lead", company="Acme Consulting", location="Madrid"))
    assert est == {"text": "EUR 85k-105k gross a year", "basis": "Big Four senior manager band in Madrid."}
