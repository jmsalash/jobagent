"""Acting on the reviewer notes: the candidate decides, one revision does it."""
import json

from fastapi.testclient import TestClient

from jobagent import db
from jobagent.core import pipeline as mod
from jobagent.core.critics import Critique
from jobagent.cv.docx_edit import DocxPackage
from jobagent.web import app as app_module
from tests.core.test_pipeline_compose import ANALYSIS, _content, _wire, env  # noqa: F401


def test_their_decisions_become_one_list_of_instructions():
    out = mod.review_instructions(
        [{"note": "Letter says a decade of SAP", "comment": "say ten years across industries"},
         {"note": "Drop 'consultancy work'", "comment": ""}, {"note": "", "comment": "x"}],
        ["Mention Azure", "  "])
    assert out == ["Letter says a decade of SAP\n  The candidate says how: say ten years across industries",
                   "Drop 'consultancy work'",
                   "Suggestion the candidate accepted: Mention Azure"]


async def _finished_pack(env, monkeypatch):
    conn, out, job_id, app_id = env
    _wire(monkeypatch, [(["blocking: the letter says consultancy work"], [], True)] * 2)
    db.save_analysis(conn, job_id, json.dumps(ANALYSIS.to_dict()), json.dumps({"score": 70}))
    await mod.generate_pack(ANALYSIS, "master text", conn, out, job_id, app_id, level="high")
    return conn, job_id, app_id


async def test_a_revision_edits_the_kept_draft_and_their_letter(env, monkeypatch):
    conn, job_id, app_id = await _finished_pack(env, monkeypatch)
    row = db.get_application(conn, app_id)
    assert row["status"] == "critics_unresolved"
    db.update_application(conn, app_id, cover_letter="Hi Acme team,\n\nMy own edit.\n\nBest,\nAlex")
    seen = {}

    async def fake_compose(analysis, t, master_text, evidence=None, previous=None,
                           blocking=None, ad_text="", model=None, extra_source=""):
        seen.update(previous=previous, blocking=blocking, model=model)
        return _content("R"), "Hi Acme team,\n\nRevised.\n\nBest,\nAlex", [], {}

    async def fake_auth(m, cv, letter, evidence=None):
        return Critique("authenticity", True, ["All claims supported."])

    monkeypatch.setattr(mod, "compose", fake_compose)
    monkeypatch.setattr(mod, "authenticity_critique", fake_auth)
    status = await mod.revise_pack(conn, job_id, app_id, ["Drop 'consultancy work'"])
    assert status == "ready"
    assert seen["previous"]["summary"] == ["Summary 2."]          # the kept draft, not a fresh one
    assert seen["previous"]["letter"].endswith("My own edit.\n\nBest,\nAlex")
    assert seen["blocking"] == ["Drop 'consultancy work'"] and seen["model"] == "fast"
    row = db.get_application(conn, app_id)
    assert "Summary R." in DocxPackage.load(row["cv_path"]).extract_text()
    assert row["cover_letter"].endswith("Revised.\n\nBest,\nAlex")
    assert [c["critic"] for c in json.loads(row["critiques_json"])] == ["authenticity"]


def test_nothing_to_change_closes_the_review_without_a_rewrite(tmp_path, monkeypatch):
    client = TestClient(app_module.create_app(tmp_path / "t.db", tmp_path / "out"))
    conn = db.connect(tmp_path / "t.db")
    job = db.create_job(conn, title="x", company="y", location="", source="ondemand",
                        apply_url="", description="")
    aid = db.create_application(conn, job, "critics_unresolved")

    async def must_not_run(*a, **k):
        raise AssertionError("no model call when there is nothing to change")
    monkeypatch.setattr(app_module, "revise_pack", must_not_run)
    r = client.post(f"/api/applications/{aid}/review", json={"fix": [], "apply": []}).json()
    assert r == {"status": "ready", "revising": False}


async def test_a_pack_without_saved_content_is_revised_from_its_page_structure(env, monkeypatch):
    conn, job_id, app_id = await _finished_pack(env, monkeypatch)
    row = db.get_application(conn, app_id)
    (__import__("pathlib").Path(row["cv_path"]).parent / mod.CONTENT_FILE).unlink()
    seen = {}

    async def fake_compose(analysis, t, master_text, evidence=None, previous=None,
                           blocking=None, ad_text="", model=None, extra_source=""):
        seen.update(previous=previous, extra=extra_source)
        return _content("R"), "Hi Acme team,\n\nRevised.\n\nBest,\nAlex", [], {}

    async def fake_auth(m, cv, letter, evidence=None):
        return Critique("authenticity", True, [])

    monkeypatch.setattr(mod, "compose", fake_compose)
    monkeypatch.setattr(mod, "authenticity_critique", fake_auth)
    await mod.revise_pack(conn, job_id, app_id, ["fix"])
    # Structured like a draft, not a blob of page text, and its wording counts as approved.
    assert seen["previous"]["summary"] == ["Summary 2."]
    assert [b["text"] for b in seen["previous"]["roles"][0]["bullets"]] == ["Bullet 2 0."]
    assert "Bullet 2 0." in seen["extra"]


async def test_a_revision_that_loses_the_tailoring_leaves_the_cv_alone(env, monkeypatch):
    conn, job_id, app_id = await _finished_pack(env, monkeypatch)
    before = DocxPackage.load(db.get_application(conn, app_id)["cv_path"]).extract_text()

    async def fake_compose(analysis, t, master_text, evidence=None, previous=None,
                           blocking=None, ad_text="", model=None, extra_source=""):
        report = [f"{r.label}: missing from the draft, master wording used" for r in t.roles]
        return _content("BROKEN"), "Hi Acme team,\n\nNew letter.\n\nBest,\nAlex", report, {}

    async def fake_auth(m, cv, letter, evidence=None):
        return Critique("authenticity", True, [])

    monkeypatch.setattr(mod, "compose", fake_compose)
    monkeypatch.setattr(mod, "authenticity_critique", fake_auth)
    await mod.revise_pack(conn, job_id, app_id, ["fix the letter"])
    row = db.get_application(conn, app_id)
    assert DocxPackage.load(row["cv_path"]).extract_text() == before
    assert row["cover_letter"].endswith("New letter.\n\nBest,\nAlex")
    assert "left as it was" in row["tailoring_json"]


def test_a_kept_bullet_survives_a_mis_copied_source():
    from jobagent.core.compose import Sources, validate
    from jobagent.cv.compose import parse_template
    from tests.cv.composefix import make_template
    import tempfile, pathlib
    with tempfile.TemporaryDirectory() as d:
        path = pathlib.Path(d) / "t.docx"
        make_template(path)
        t = parse_template(path)
    kept = "Owned the R&D strategy for the Atlas project as chief researcher."
    draft = {"headline": t.headline, "summary": list(t.summary),
             "skills": [{"label": l, "text": x} for l, x in t.skills],
             "roles": [{"scope": None, "bullets": [{"text": kept, "source": "Owned the R&D strategy for the Moonsho", "priority": 1}]}
                       for _ in t.roles]}
    content, report = validate(draft, t, Sources("record text", None, "previous draft: " + kept))
    assert content.roles[0].bullets[0].text == kept
    assert not any("source not found" in r for r in report)
