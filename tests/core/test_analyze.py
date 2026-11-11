from jobagent.core import analyze as mod
from jobagent.core.analyze import JobAnalysis, analyze

FAKE = {
    "title": "Head of AI", "company": "Acme", "seniority": "director", "sector": "fintech",
    "location": "London", "country": "United Kingdom", "remote_policy": "hybrid",
    "employment_type": "full_time", "salary_disclosed": True, "salary_min": 120000,
    "salary_max": 150000, "salary_currency": "GBP", "salary_is_estimate": False,
    "must_haves": ["LLMs", "team leadership"], "nice_to_haves": ["fintech background"],
    "red_flags": [], "role_family": "ai_leader", "ad_vocabulary": ["stakeholder engagement"],
}


async def test_analyze_maps_llm_json(monkeypatch):
    async def fake(system, prompt, timeout=180.0, model=None):
        assert "Head of AI ad text" in prompt
        return dict(FAKE)
    monkeypatch.setattr(mod, "ask_json", fake)
    a = await analyze("Head of AI ad text")
    assert a.company == "Acme" and a.role_family == "ai_leader" and a.salary_min == 120000


async def test_analyze_coerces_bad_enums(monkeypatch):
    bad = dict(FAKE, remote_policy="sometimes", role_family="")
    async def fake(system, prompt, timeout=180.0, model=None):
        return bad
    monkeypatch.setattr(mod, "ask_json", fake)
    a = await analyze("ad")
    assert a.remote_policy == "unclear" and a.role_family == "general"


def test_roundtrip_dict():
    a = JobAnalysis.from_dict(FAKE)
    assert JobAnalysis.from_dict(a.to_dict()) == a
