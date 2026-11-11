"""The default pack path: the CV is written from the career record, reviewed, revised
with blocking notes only, and the best round is kept."""
import json

import pytest

from jobagent import db
from jobagent.core import pipeline as mod
from jobagent.core.analyze import JobAnalysis
from jobagent.core.critics import Critique
from jobagent.cv import masters
from jobagent.cv.compose import Bullet, CVContent, RoleContent
from jobagent.cv.docx_edit import DocxPackage
from tests.cv.composefix import make_template

ANALYSIS = JobAnalysis(title="Head of AI", company="Acme", country="United Kingdom",
                       remote_policy="hybrid", role_family="ai_leader")


@pytest.fixture
def env(tmp_path, monkeypatch):
    cvdir = tmp_path / "CV"
    cvdir.mkdir()
    make_template(cvdir / "cv-template-UK.docx")
    monkeypatch.setattr(masters, "MASTERS_DIR", cvdir)
    monkeypatch.setattr(mod, "_page_budget", lambda master: None)
    monkeypatch.setattr(mod, "export_pdf", lambda p: None)
    conn = db.connect(tmp_path / "t.db")
    job_id = db.create_job(conn, title="(queued)", company="", location="",
                           source="ondemand", apply_url="", description="")
    app_id = db.create_application(conn, job_id, "generating")
    out = tmp_path / "output"
    out.mkdir()
    return conn, out, job_id, app_id


def _content(tag):
    return CVContent(headline="AI LEADER  ·  HEAD OF AI", summary=[f"Summary {tag}."],
                     skills=[("AI", "LLMs")],
                     roles=[RoleContent(None, [Bullet(f"Bullet {tag} {i}.")]) for i in range(3)])


def _wire(monkeypatch, verdicts, letter="Hi Acme team,\n\nShort note.\n\nBest,\nAlex"):
    """verdicts: per round, (recruiter notes, authenticity notes, auth passed)."""
    calls = []

    async def fake_compose(analysis, t, master_text, evidence=None, previous=None, blocking=None, ad_text=""):
        calls.append({"previous": previous, "blocking": blocking})
        return _content(len(calls)), letter, [], {}

    rounds = iter(verdicts)
    state = {}

    async def fake_recruiter(a, cv, l, evidence=None):
        state["v"] = next(rounds)
        notes = state["v"][0]
        return Critique("recruiter", not any(n.startswith("blocking") for n in notes), notes)

    async def fake_auth(m, cv, l, evidence=None):
        _, notes, ok = state["v"]
        return Critique("authenticity", ok, notes)

    async def no_letter(*a, **k):
        raise AssertionError("a clean draft must not pay for a second letter call")

    monkeypatch.setattr(mod, "compose", fake_compose)
    monkeypatch.setattr(mod, "recruiter_critique", fake_recruiter)
    monkeypatch.setattr(mod, "authenticity_critique", fake_auth)
    monkeypatch.setattr(mod, "draft_cover_letter", no_letter)
    return calls


async def test_a_clean_first_draft_ships_after_one_round(env, monkeypatch):
    conn, out, job_id, app_id = env
    calls = _wire(monkeypatch, [(["improvement: more GCP"], [], True)])
    status = await mod.generate_pack(ANALYSIS, "master text", conn, out, job_id, app_id, level="high")
    row = db.get_application(conn, app_id)
    assert status == "ready" and len(calls) == 1
    text = DocxPackage.load(row["cv_path"]).extract_text()
    assert "Summary 1." in text and "Bullet 1 0." in text
    assert "written from the career record" in row["tailoring_json"]


async def test_a_failed_round_is_revised_with_its_blocking_notes_only(env, monkeypatch):
    conn, out, job_id, app_id = env
    calls = _wire(monkeypatch, [
        (["blocking: letter says eight years on embodied systems", "improvement: name SAP"],
         ["overreach: 'open-weight': not in the record"], False),
        ([], [], True),
    ])
    status = await mod.generate_pack(ANALYSIS, "master text", conn, out, job_id, app_id, level="high")
    assert status == "ready" and len(calls) == 2
    second = calls[1]
    assert second["previous"]["summary"] == ["Summary 1."]
    assert second["blocking"] == ["blocking: letter says eight years on embodied systems",
                                  "overreach: 'open-weight': not in the record"]


async def test_the_round_with_the_fewest_blocking_problems_is_the_one_kept(env, monkeypatch):
    conn, out, job_id, app_id = env
    _wire(monkeypatch, [
        (["blocking: a"], [], True),
        (["blocking: b", "blocking: c", "blocking: d"], [], True),
        (["blocking: e", "blocking: f"], [], True),
    ])
    status = await mod.generate_pack(ANALYSIS, "master text", conn, out, job_id, app_id, level="high")
    row = db.get_application(conn, app_id)
    assert status == "critics_unresolved"
    assert "Summary 1." in DocxPackage.load(row["cv_path"]).extract_text()
    assert json.loads(row["critiques_json"])[0]["notes"] == ["blocking: a"]
    assert any("kept round 1 of 2" in f for f in json.loads(row["tailoring_json"])["failed"])


async def test_a_refused_claim_gets_the_letter_redrafted_against_the_printed_cv(env, monkeypatch):
    conn, out, job_id, app_id = env
    _wire(monkeypatch, [([], [], True)])

    async def compose_with_refusal(*a, **k):
        return _content(1), "Hi Acme team,\n\nMentions the refused bullet.\n\nBest,\nAlex", \
            ["Contoso Labs: dropped 'x': source not found"], {}

    redrafted = {}

    async def letter(analysis, cv_text, critique_notes=None, evidence=None, model=None, ad_text=""):
        redrafted["cv"] = cv_text
        return "Hi Acme team,\n\nRedrafted.\n\nBest,\nAlex"

    monkeypatch.setattr(mod, "compose", compose_with_refusal)
    monkeypatch.setattr(mod, "draft_cover_letter", letter)
    await mod.generate_pack(ANALYSIS, "master text", conn, out, job_id, app_id, level="high")
    assert "Bullet 1 0." in redrafted["cv"]
    assert "Redrafted" in db.get_application(conn, app_id)["cover_letter"]
