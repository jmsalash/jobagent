import pytest
from jobagent.core import letters as mod
from jobagent.core.analyze import JobAnalysis
from jobagent.core.letters import draft_cover_letter, validate_writing_rules
from jobagent.core.llm import LLMError


def test_prompt_forbids_inventing_a_technical_diagnosis():
    # Bug: a real letter asserted "because the training mixture, not the architecture
    # alone, was the bottleneck", a specific technical judgment about a project that
    # appears nowhere in the CV or canonical facts.
    s = mod.SYSTEM.lower()
    assert "diagnosis" in s or "technical judgment" in s or "root cause" in s
    assert "career record" in s


def test_prompt_addresses_the_employer_not_the_recruiting_agency():
    # Bug: a real letter was addressed "Dear Hiring Team at European Tech Recruit",
    # the recruiting agency, rather than the actual employer.
    s = mod.SYSTEM.lower()
    assert "agency" in s
    assert "neutral salutation" in s or "dear hiring team," in s


def test_validate_writing_rules():
    assert validate_writing_rules("Clean letter text.") == []
    assert any("em dash" in v for v in validate_writing_rules("bad — dash"))


async def test_draft_redrafts_on_violation(monkeypatch):
    outputs = iter(["Dear team — I am great", "Dear team, I am great"])
    async def fake(system, prompt, timeout=180.0, model=None):
        return next(outputs)
    monkeypatch.setattr(mod, "ask", fake)
    letter = await draft_cover_letter(JobAnalysis(company="Acme"), "cv text")
    assert "—" not in letter


async def test_draft_gives_up_after_one_redraft(monkeypatch):
    async def fake(system, prompt, timeout=180.0, model=None):
        return "always — broken"
    monkeypatch.setattr(mod, "ask", fake)
    with pytest.raises(LLMError):
        await draft_cover_letter(JobAnalysis(), "cv")


async def test_evidence_reaches_prompt(monkeypatch):
    seen = {}
    async def fake(system, prompt, timeout=180.0, model=None):
        seen["prompt"] = prompt
        return "Dear team, I am great."
    monkeypatch.setattr(mod, "ask", fake)
    await draft_cover_letter(JobAnalysis(company="Acme"), "cv text",
                             evidence=["ROS/Gazebo simulation experience"])
    assert "Candidate-supplied evidence" in seen["prompt"]
    assert "ROS/Gazebo simulation experience" in seen["prompt"]


async def test_no_evidence_block_when_absent_byte_identical(monkeypatch):
    seen = {}
    async def fake(system, prompt, timeout=180.0, model=None):
        seen["prompt"] = prompt
        return "Dear team, I am great."
    monkeypatch.setattr(mod, "ask", fake)
    await draft_cover_letter(JobAnalysis(company="Acme"), "cv text")
    without_kwarg = seen["prompt"]
    await draft_cover_letter(JobAnalysis(company="Acme"), "cv text", evidence=None)
    with_none = seen["prompt"]
    assert without_kwarg == with_none
    assert "Candidate-supplied evidence" not in without_kwarg


def test_the_letter_is_short_informal_and_personal():
    # He read a real letter ("Entrepreneur in Residence / Product Lead", JetBrains) and
    # said it smelled of an LLM from line one: four dense paragraphs walking the ad's
    # requirements one by one. He wants it shorter, informal, personal.
    flat = " ".join(mod.SYSTEM.split())
    assert "120-180 words" in flat
    assert "informal" in flat
    assert "Never open with \"I am applying\"" in flat
    assert "Hi <company> team," in flat
    assert "the candidate's first name" in flat


def _words(n):
    return " ".join(["word"] * n)


def test_a_long_letter_or_a_stock_opener_is_sent_back():
    assert any("words" in v for v in validate_writing_rules(_words(260)))
    assert validate_writing_rules(_words(170)) == []
    assert any("opener" in v for v in validate_writing_rules("Dear team,\n\nI am applying for the role."))
    assert any("opener" in v for v in validate_writing_rules("Hi team,\n\nI am writing to express my interest."))


async def test_a_letter_still_too_long_after_the_redraft_is_kept_not_fatal(monkeypatch):
    # Length and opener are style: worth one redraft, never worth losing the whole pack.
    async def fake(system, prompt, timeout=None, model=None):
        return "Hi Acme team,\n\n" + _words(240)
    monkeypatch.setattr(mod, "ask", fake)
    letter = await draft_cover_letter(JobAnalysis(company="Acme"), "cv text")
    assert letter.startswith("Hi Acme team")


async def test_the_letter_sees_the_ad_itself(monkeypatch):
    # The analysis has no word about what the company does, so a letter written from it
    # alone comes out generic. The ad as posted is what lets it be about this company.
    seen = {}

    async def fake(system, prompt, timeout=180.0, model=None):
        seen["prompt"] = prompt
        return "Hi Acme team,\n\nShort.\n\nBest,\nAlex"
    monkeypatch.setattr(mod, "ask", fake)
    await draft_cover_letter(JobAnalysis(company="Acme"), "cv text",
                             ad_text="Acme builds robots that sort recycling." + "x" * 20000)
    assert "Acme builds robots that sort recycling." in seen["prompt"]
    assert len(seen["prompt"]) < 20000


def test_the_signoff_is_always_the_candidates_name(monkeypatch):
    # A revision once signed a letter "Daniel". The name is set by code, not the model.
    monkeypatch.setattr(mod, "load_rules", lambda: 'Some rule.\n- Sign cover letters as "Ana María".\n')
    assert mod.fix_signoff("Hi Acme team,\n\nText.\n\nBest,\nDaniel").endswith("Best,\nAna María\n")
    assert mod.fix_signoff("Hi Acme team,\n\nText.").endswith("Text.\n\nBest,\nAna María\n")
    monkeypatch.setattr(mod, "load_rules", lambda: "")
    monkeypatch.setattr(mod, "candidate_name", lambda: "Alex Rivera")
    assert mod.fix_signoff("Hi,\n\nText.\n\nKind regards,\nBob").endswith("Kind regards,\nAlex\n")


def test_a_closing_in_any_language_keeps_its_place_and_gets_the_right_name(monkeypatch):
    from jobagent.core import letters
    monkeypatch.setattr(letters, "signoff_name", lambda: "Ana María")
    es = "Estimado equipo:\n\nTexto.\n\nUn cordial saludo,\nAna"
    assert letters.fix_signoff(es) == "Estimado equipo:\n\nTexto.\n\nUn cordial saludo,\nAna María\n"
    fr = "Madame,\n\nTexte.\n\nBien cordialement,"
    assert letters.fix_signoff(fr).endswith("Bien cordialement,\nAna María\n")
    assert letters.fix_signoff("Hi,\n\nText.").endswith("Best,\nAna María\n")


def test_an_invented_name_on_the_closing_line_is_replaced(monkeypatch):
    from jobagent.core import letters
    monkeypatch.setattr(letters, "signoff_name", lambda: "Ana María")
    assert letters.fix_signoff("Hello,\n\nText.\n\nBest, Marco") == "Hello,\n\nText.\n\nBest,\nAna María\n"
    assert letters.fix_signoff("Hello,\n\nText.\n\nBest,\nMarco") == "Hello,\n\nText.\n\nBest,\nAna María\n"
