import pytest

from jobagent.core import compose as mod
from jobagent.core.analyze import JobAnalysis
from jobagent.core.compose import Sources, validate
from jobagent.cv.compose import parse_template
from tests.cv.composefix import RECORD, make_template


@pytest.fixture
def t(tmp_path):
    return parse_template(make_template(tmp_path / "m.docx"))


@pytest.fixture
def sources():
    return Sources(RECORD, ["He taught 30 students at Code Academy."], "Master summary with 20+ years.")


def _draft(**over):
    d = {
        "headline": "AI LEADER  ·  HEAD OF AI",
        "summary": ["AI leader with 20+ years in software."],
        "skills": [{"label": "AI", "text": "LLMs"}, {"label": "Cloud", "text": "GCP"},
                   {"label": "Lead", "text": "Hiring"}],
        "roles": [
            {"scope": "Language app.", "bullets": [
                {"text": "Built it on Google Cloud (GCP) with 220+ graded texts.",
                 "source": "Built the app on Google Cloud (GCP) with serverless functions",
                 "priority": 1}]},
            {"scope": None, "bullets": [
                {"text": "Built the AI and robotics team from scratch, hiring 4 engineers.",
                 "source": "Built the AI and robotics team from scratch: 4 engineers",
                 "priority": 1}]},
            {"scope": None, "bullets": [
                {"text": "Led 11 developers in London and 8 in Poland.",
                 "source": "Led 11 developers in London plus an offshore team of 8 in Poland.",
                 "priority": 2}]},
        ],
    }
    d.update(over)
    return d


def test_a_clean_draft_passes_untouched(t, sources):
    c, report = validate(_draft(), t, sources)
    assert report == []
    assert c.roles[1].bullets[0].text.startswith("Built the AI and robotics team")


def test_a_bullet_whose_source_is_not_in_the_record_is_dropped(t, sources):
    d = _draft()
    d["roles"][1]["bullets"].append({"text": "Ran a quantum computing lab.",
                                     "source": "ran a quantum computing lab for two years"})
    c, report = validate(d, t, sources)
    assert all("quantum" not in b.text for b in c.roles[1].bullets)
    assert any("source not found" in r for r in report)


def test_a_number_the_record_does_not_hold_is_refused(t, sources):
    d = _draft()
    d["roles"][2]["bullets"][0]["text"] = "Led 14 developers in London."
    c, report = validate(d, t, sources)
    # the role's only bullet failed, so the master's own wording stands in
    assert c.roles[2].bullets[0].text == "Led 11 developers."
    assert any("14" in r for r in report)


def test_evidence_counts_as_a_source(t, sources):
    d = _draft()
    d["roles"][0]["bullets"].append({"text": "Taught 30 students.",
                                     "source": "He taught 30 students at Code Academy."})
    c, _ = validate(d, t, sources)
    assert c.roles[0].bullets[-1].text == "Taught 30 students."


def test_machine_words_are_refused_and_em_dashes_replaced(t, sources):
    d = _draft()
    d["roles"][0]["bullets"][0]["text"] = "Spearheaded the app — on Google Cloud (GCP)."
    d["summary"] = ["AI leader — 20+ years in software."]
    c, report = validate(d, t, sources)
    assert c.summary == ["AI leader, 20+ years in software."]
    assert any("spearhead" in r.lower() for r in report)


def test_a_missing_role_falls_back_to_the_master_and_the_order_holds(t, sources):
    d = _draft()
    d["roles"] = d["roles"][:2]
    c, report = validate(d, t, sources)
    assert len(c.roles) == 3 and c.roles[2].bullets[0].text == "Led 11 developers."
    assert any("missing from the draft" in r for r in report)


def test_an_unusable_headline_or_summary_falls_back_to_the_master(t, sources):
    c, report = validate(_draft(headline="CHIEF EVERYTHING OFFICER WITH NO SEPARATOR",
                                summary=["Led 400 people."]), t, sources)
    assert c.headline == "AI LEADER  ·  HEAD OF AI"
    assert c.summary == ["Master summary with 20+ years."]
    assert len(report) == 2


def test_languages_are_never_taken_from_the_model(t, sources):
    d = _draft()
    d["skills"].append({"label": "Languages", "text": "Klingon"})
    c, _ = validate(d, t, sources)
    assert all(label != "Languages" for label, _ in c.skills)


async def test_a_revision_sends_the_previous_draft_and_only_the_blocking_notes(t, monkeypatch):
    seen = {}

    async def fake_ask_json(system, prompt, timeout=None, model=None):
        seen["system"], seen["prompt"] = system, prompt
        return {**_draft(), "letter": "Hi Acme team,\n\nHello.\n\nBest,\nAlex"}

    monkeypatch.setattr(mod, "ask_json", fake_ask_json)
    monkeypatch.setattr(mod, "load_career", lambda: RECORD)
    monkeypatch.setattr(mod, "career_block", lambda: "\n\nRECORD\n" + RECORD)
    a = JobAnalysis(title="Head of AI", company="Acme")
    content, letter, report, raw = await mod.compose(
        a, t, "Master summary with 20+ years.", previous={"headline": "OLD"},
        blocking=["blocking: the letter claims eight years on embodied systems"])
    assert seen["system"] is mod.REVISE_SYSTEM
    assert '"headline": "OLD"' in seen["prompt"]
    assert "eight years on embodied systems" in seen["prompt"]
    assert letter.startswith("Hi Acme team") and report == []


def test_a_headline_wider_than_the_masters_is_refused(t, sources):
    c, report = validate(_draft(headline="AI LEADER  ·  HEAD OF AI  ·  DIRECTOR OF AI AND ROBOTICS"),
                         t, sources)
    assert c.headline == "AI LEADER  ·  HEAD OF AI" and report


def test_a_sentence_in_a_skills_line_is_refused(t, sources):
    d = _draft()
    d["skills"].append({"label": "Hands-on with emerging technologies today",
                        "text": "Prototyping with LLMs"})
    c, report = validate(d, t, sources)
    assert all(not l.startswith("Hands-on") for l, _ in c.skills)
    assert any("too long" in r for r in report)
