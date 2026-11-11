"""A CV from a description of the role, when there is no ad."""
from fastapi.testclient import TestClient

from jobagent import db
from jobagent.core import analyze as an
from jobagent.web import app as app_module


async def test_a_description_carries_no_place_pay_or_work_model(monkeypatch):
    async def fake(system, prompt, model=None):
        assert "consultancy role" in prompt
        return {"title": "AI Consultant", "location": "Madrid", "remote_policy": "remote",
                "salary_min": 90000, "red_flags": ["x"], "must_haves": ["Client delivery"]}
    monkeypatch.setattr(an, "ask_json", fake)
    a = await an.analyze_brief("a consultancy role")
    assert (a.title, a.location, a.remote_policy, a.salary_min, a.red_flags) == \
        ("AI Consultant", "", "unclear", None, [])
    text = an.brief_as_ad("a consultancy role", a)
    assert text.startswith("No job ad.") and "- Client delivery" in text


def test_a_description_goes_straight_to_the_cv(tmp_path, monkeypatch):
    seen = {}

    async def fake_brief(brief, conn, out, job_id, app_id, level=None):
        seen.update(brief=brief, level=level)
        return app_id

    async def must_not_run(*a, **k):
        raise AssertionError("a description is not scored as an ad")
    monkeypatch.setattr(app_module, "run_brief", fake_brief)
    monkeypatch.setattr(app_module, "run_ondemand", must_not_run)
    with TestClient(app_module.create_app(tmp_path / "t.db", tmp_path / "out")) as client:
        r = client.post("/api/packs", json={"input": "a consultancy role", "brief": True, "level": "low"})
        assert r.status_code == 200
        assert client.post("/api/packs", json={"input": "x", "brief": True, "level": "max"}).status_code == 400
    assert seen == {"brief": "a consultancy role", "level": "low"}
