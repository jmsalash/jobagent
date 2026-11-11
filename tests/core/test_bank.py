"""The phrase bank (written once, checked by code) and the levels that assemble CVs from it."""
import json

import pytest
from fastapi.testclient import TestClient

from jobagent import db
from jobagent.core import bank, career
from jobagent.core import pipeline as pipe
from jobagent.core import select as sel
from jobagent.core.analyze import JobAnalysis
from jobagent.core.compose import Sources
from jobagent.core.critics import Critique
from jobagent.cv import masters
from jobagent.cv.compose import parse_template
from jobagent.cv.docx_edit import DocxPackage
from jobagent.web import app as app_module
from tests.cv.composefix import RECORD, make_template

ANALYSIS = JobAnalysis(title="Head of Data", company="Acme", country="United Kingdom",
                       remote_policy="hybrid")

DRAFT = {
    "headlines": [{"text": "AI LEADER  ·  CTO", "angle": "leadership"},
                  {"text": "WAY TOO LONG A HEADLINE THAT WILL NEVER FIT  ·  ON ONE LINE OF THE PAGE AT ALL",
                   "angle": "x"}],
    "summaries": [{"paragraphs": ["Leader with 20+ years in data."], "angle": "data"},
                  {"paragraphs": ["Led 400 people."], "angle": "invented"}],
    "skills": [{"label": "Cloud", "text": "GCP, AWS", "tags": ["cloud"]},
               {"label": "Languages", "text": "Klingon", "tags": []}],
    "roles": [
        {"scopes": [{"text": "Language app.",
                     "source": "Built the app on Google Cloud (GCP) with serverless functions"},
                    {"text": "Language app loved by career changers.", "source": "career changers loved it a lot"}],
         "bullets": [
            {"text": "Built it on Google Cloud (GCP) with 220+ graded texts.",
             "source": "Built the app on Google Cloud (GCP) with serverless functions", "tags": ["cloud"]}]},
        {"scopes": [], "bullets": [
            {"text": "Managed robotics partners and integrated their manipulators.",
             "source": "Managed robotics partners; integrated third-party manipulators", "tags": ["partners"]},
            {"text": "Ran a quantum lab.", "source": "ran a quantum lab for years and years", "tags": []}]},
        {"scopes": [], "bullets": [
            {"text": "Led 11 developers in London and 8 in Poland.",
             "source": "Led 11 developers in London plus an offshore team of 8 in Poland.",
             "tags": ["leadership"]}]},
    ],
}


@pytest.fixture
def setup(tmp_path, monkeypatch):
    cvdir = tmp_path / "cv"
    cvdir.mkdir()
    make_template(cvdir / "cv-template.docx")
    monkeypatch.setattr(masters, "MASTERS_DIR", cvdir)
    rec = tmp_path / "career.md"
    rec.write_text(RECORD)
    monkeypatch.setattr(career, "CAREER_PATH", rec)
    t = parse_template(cvdir / "cv-template.docx")
    return t, rec


def test_only_phrases_that_pass_the_checks_enter_the_bank(setup):
    t, _ = setup
    b, report = bank.validate(DRAFT, t, Sources(RECORD, None, "Master summary with 20+ years."))
    assert [h["text"] for h in b["headlines"]] == ["AI LEADER  ·  HEAD OF AI", "AI LEADER  ·  CTO"]
    assert [s["angle"] for s in b["summaries"]] == ["template", "data"]          # 400 refused
    assert all(k["label"] != "Languages" for k in b["skills"])
    role1 = [x["text"] for x in b["roles"][1]["bullets"]]
    assert "Managed robotics partners and integrated their manipulators." in role1
    assert not any("quantum" in x for x in role1)
    # The template's own wording is always there, so a role is never empty.
    assert b["roles"][2]["bullets"][0]["text"] == "Led 11 developers."
    assert [c["text"] for c in b["roles"][0]["scopes"]] == ["Language app.", "Language app."]
    assert any("scope line without a source" in r for r in report)
    assert len(report) == 5


async def test_building_saves_the_bank_and_knows_when_it_is_out_of_date(setup, monkeypatch):
    _, rec = setup

    async def fake(system, prompt, timeout=None, model=None):
        assert prompt.index("CAREER RECORD") < prompt.index("Fixed role list")   # cacheable order
        return DRAFT

    monkeypatch.setattr(bank, "ask_json", fake)
    assert bank.status() == "missing"
    await bank.build_bank()
    assert bank.status() == "ready" and bank.counts(bank.load_bank()["bank"])["bullets"] >= 5
    rec.write_text(RECORD + "\n- A new fact.\n")
    assert bank.status() == "stale"


def test_the_selector_can_only_place_approved_phrases(setup):
    t, _ = setup
    b, _ = bank.validate(DRAFT, t, Sources(RECORD, None, ""))
    choice = {"headline": "H1", "summary": "S1", "skills": ["K0", "K1", "K2", "K3", "NOPE"],
              "roles": [{"scope": "R0C1", "bullets": ["R0B1", "R0B0"]},
                        {"bullets": ["R1B2", "invented text"]}, {}]}
    content, report = sel.assemble(choice, b, t)
    assert content.headline == "AI LEADER  ·  CTO"
    assert content.roles[0].scope == "Language app."
    assert [x.text for x in content.roles[0].bullets][0].startswith("Built it on Google Cloud")
    assert [x.text for x in content.roles[1].bullets] == ["Managed robotics partners and integrated their manipulators."]
    assert content.roles[2].bullets[0].text == "Led 11 developers."         # nothing picked
    assert any("no valid bullet" in r for r in report)
    every = {x["text"] for r in b["roles"] for x in r["bullets"]}
    assert all(x.text in every for r in content.roles for x in r.bullets)


@pytest.fixture
def env(setup, tmp_path, monkeypatch):
    monkeypatch.setattr(pipe, "_page_budget", lambda master: None)
    monkeypatch.setattr(pipe, "export_pdf", lambda p: None)
    conn = db.connect(tmp_path / "t.db")
    job_id = db.create_job(conn, title="(queued)", company="", location="",
                           source="ondemand", apply_url="", description="")
    app_id = db.create_application(conn, job_id, "generating")
    out = tmp_path / "out"
    out.mkdir()
    calls = {"bank": 0, "select": 0, "adapt": 0, "review": 0, "letter_models": []}

    async def fake_build(evidence=None):
        calls["bank"] += 1
        t = parse_template(masters.template_path(None))
        b, _ = bank.validate(DRAFT, t, Sources(RECORD, None, ""))
        stored = {"built": "now", "fingerprint": bank.fingerprint(), "bank": b, "report": []}
        bank.bank_path().write_text(json.dumps(stored))
        return stored

    async def fake_select(analysis, b, t, blocking=None):
        calls["select"] += 1
        return sel.assemble({"headline": "H1", "summary": "S1", "skills": ["K0", "K1", "K2"],
                             "roles": [{"bullets": ["R0B1"]}, {"bullets": ["R1B2"]}, {}]}, b, t)

    async def fake_adapt(content, analysis, master_text, evidence=None):
        calls["adapt"] += 1
        content.summary = ["Adapted summary with 20+ years."]
        return []

    async def fake_letter(analysis, cv_text, critique_notes=None, evidence=None, model=None, ad_text=""):
        calls["letter_models"].append(model)
        return "Hi Acme team,\n\nShort.\n\nBest,\nAlex"

    async def fake_review(a, cv, letter, evidence=None):
        calls["review"] += 1
        return Critique("recruiter", True, ["improvement: fine"])

    monkeypatch.setattr(bank, "build_bank", fake_build)
    monkeypatch.setattr(pipe, "select", fake_select)
    monkeypatch.setattr(pipe, "adapt", fake_adapt)
    monkeypatch.setattr(pipe, "draft_cover_letter", fake_letter)
    async def fake_auth(m, cv, letter, evidence=None):
        calls["letter_checks"] = calls.get("letter_checks", 0) + 1
        bad = "used by athletes" in letter
        return Critique("authenticity", not bad, ["overreach: 'used by athletes': not in the record"] if bad else [])

    monkeypatch.setattr(pipe, "recruiter_critique", fake_review)
    monkeypatch.setattr(pipe, "authenticity_critique", fake_auth)
    return conn, out, job_id, app_id, calls


async def test_quick_builds_the_bank_once_then_only_picks(env):
    conn, out, job_id, app_id, calls = env
    assert await pipe.generate_pack(ANALYSIS, "t", conn, out, job_id, app_id, level="low") == "ready"
    assert await pipe.generate_pack(ANALYSIS, "t", conn, out, job_id, app_id, level="low") == "ready"
    assert calls["bank"] == 1 and calls["select"] == 2
    assert calls["adapt"] == 0 and calls["review"] == 0
    assert calls["letter_models"] == ["fast", "fast"]       # letters need the better writer
    row = db.get_application(conn, app_id)
    assert row["level"] == "low"
    text = DocxPackage.load(row["cv_path"]).extract_text()
    assert "Managed robotics partners" in text and "AI LEADER  ·  CTO" in text


async def test_balanced_adapts_the_summary_and_is_reviewed_once(env):
    conn, out, job_id, app_id, calls = env
    await pipe.generate_pack(ANALYSIS, "t", conn, out, job_id, app_id, level="mid")
    row = db.get_application(conn, app_id)
    assert calls["adapt"] == 1 and calls["review"] == 1
    assert calls["letter_models"] == ["fast"]
    assert "Adapted summary" in DocxPackage.load(row["cv_path"]).extract_text()
    assert "phrase bank (mid)" in row["tailoring_json"]


async def test_no_level_means_balanced(env):
    conn, out, job_id, app_id, calls = env
    await pipe.generate_pack(ANALYSIS, "t", conn, out, job_id, app_id)
    assert db.get_application(conn, app_id)["level"] == "mid"


def test_the_bank_endpoints_report_status(setup, tmp_path, monkeypatch):
    client = TestClient(app_module.create_app(tmp_path / "t.db", tmp_path / "out"))
    r = client.get("/api/bank").json()
    assert r["state"] == "missing" and r["bank"] is None and r["counts"]["bullets"] == 0


def test_a_bad_level_is_refused(setup, tmp_path):
    client = TestClient(app_module.create_app(tmp_path / "t.db", tmp_path / "out"))
    conn = db.connect(tmp_path / "t.db")
    job = db.create_job(conn, title="x", company="y", location="", source="ondemand",
                        apply_url="", description="")
    aid = db.create_application(conn, job, "scored")
    db.save_analysis(conn, job, json.dumps(ANALYSIS.to_dict()), json.dumps({"score": 50}))
    r = client.post(f"/api/applications/{aid}/pack", json={"level": "ultra"})
    assert r.status_code == 400 and "level" in r.json()["detail"]


async def test_quick_checks_its_letter_and_redrafts_an_unsupported_claim(env, monkeypatch):
    conn, out, job_id, app_id, calls = env
    letters = iter(["Hi Acme team,\n\nFitCam is used by athletes.\n\nBest,\nAlex",
                    "Hi Acme team,\n\nFitCam launched.\n\nBest,\nAlex"])
    seen = []

    async def letter(analysis, cv_text, critique_notes=None, evidence=None, model=None, ad_text=""):
        seen.append(critique_notes)
        return next(letters)

    monkeypatch.setattr(pipe, "draft_cover_letter", letter)
    await pipe.generate_pack(ANALYSIS, "t", conn, out, job_id, app_id, level="low")
    row = db.get_application(conn, app_id)
    assert row["cover_letter"].endswith("FitCam launched.\n\nBest,\nAlex")
    assert seen[1] and "used by athletes" in seen[1][0]
    assert "cover letter redrafted" in row["tailoring_json"]
