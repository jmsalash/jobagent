from jobagent.core import critics as mod
from jobagent.core.analyze import JobAnalysis
from jobagent.core.critics import authenticity_critique, recruiter_critique


async def test_recruiter_pass(monkeypatch):
    async def fake(system, prompt, timeout=180.0, model=None):
        return {"passed": True, "notes": []}
    monkeypatch.setattr(mod, "ask_json", fake)
    c = await recruiter_critique(JobAnalysis(), "cv", "letter")
    assert c.passed and c.critic == "recruiter"


async def test_recruiter_fail_carries_notes(monkeypatch):
    async def fake(system, prompt, timeout=180.0, model=None):
        return {"passed": False, "notes": ["letter is generic", "missing keyword: MLOps"]}
    monkeypatch.setattr(mod, "ask_json", fake)
    c = await recruiter_critique(JobAnalysis(), "cv", "letter")
    assert not c.passed and len(c.notes) == 2


async def test_authenticity_overreach_fails_in_code(monkeypatch):
    async def fake(system, prompt, timeout=180.0, model=None):
        return {"deviations": [
            {"text": "led 50 engineers", "classification": "overreach", "reason": "team was 11"},
            {"text": "MLOps emphasis", "classification": "supported", "reason": "taught at Code Academy"},
        ], "notes": []}
    monkeypatch.setattr(mod, "ask_json", fake)
    c = await authenticity_critique("master", "tailored", "letter")
    assert not c.passed and any("overreach" in n for n in c.notes)


async def test_authenticity_mostly_stretch_fails(monkeypatch):
    async def fake(system, prompt, timeout=180.0, model=None):
        return {"deviations": [
            {"text": "a", "classification": "stretch", "reason": "r"},
            {"text": "b", "classification": "stretch", "reason": "r"},
            {"text": "c", "classification": "supported", "reason": "r"},
        ], "notes": []}
    monkeypatch.setattr(mod, "ask_json", fake)
    c = await authenticity_critique("master", "tailored", "letter")
    assert not c.passed


async def test_authenticity_balanced_passes(monkeypatch):
    async def fake(system, prompt, timeout=180.0, model=None):
        return {"deviations": [
            {"text": "a", "classification": "supported", "reason": "r"},
            {"text": "b", "classification": "stretch", "reason": "r"},
        ], "notes": []}
    monkeypatch.setattr(mod, "ask_json", fake)
    c = await authenticity_critique("master", "tailored", "letter")
    assert c.passed


async def test_authenticity_overreach_case_and_whitespace_still_fails(monkeypatch):
    async def fake(system, prompt, timeout=180.0, model=None):
        return {"deviations": [
            {"text": "led 50 engineers", "classification": " Overreach ", "reason": "team was 11"},
            {"text": "MLOps emphasis", "classification": "supported", "reason": "taught at Code Academy"},
        ], "notes": []}
    monkeypatch.setattr(mod, "ask_json", fake)
    c = await authenticity_critique("master", "tailored", "letter")
    assert not c.passed
    assert any("overreach" in n and "led 50 engineers" in n for n in c.notes)


async def test_authenticity_unknown_classification_fails_closed(monkeypatch):
    async def fake(system, prompt, timeout=180.0, model=None):
        return {"deviations": [
            {"text": "led 50 engineers", "classification": "unsure", "reason": "unclear"},
            {"text": "MLOps emphasis", "classification": "supported", "reason": "taught at Code Academy"},
        ], "notes": []}
    monkeypatch.setattr(mod, "ask_json", fake)
    c = await authenticity_critique("master", "tailored", "letter")
    assert not c.passed
    assert any("overreach" in n and "led 50 engineers" in n for n in c.notes)


async def test_recruiter_evidence_reaches_prompt(monkeypatch):
    seen = {}
    async def fake(system, prompt, timeout=180.0, model=None):
        seen["prompt"] = prompt
        return {"passed": True, "notes": []}
    monkeypatch.setattr(mod, "ask_json", fake)
    await recruiter_critique(JobAnalysis(), "cv", "letter",
                             evidence=["ROS/Gazebo simulation experience"])
    assert "Candidate-supplied evidence" in seen["prompt"]
    assert "ROS/Gazebo simulation experience" in seen["prompt"]


async def test_recruiter_no_evidence_block_when_absent_byte_identical(monkeypatch):
    seen = {}
    async def fake(system, prompt, timeout=180.0, model=None):
        seen["prompt"] = prompt
        return {"passed": True, "notes": []}
    monkeypatch.setattr(mod, "ask_json", fake)
    await recruiter_critique(JobAnalysis(), "cv", "letter")
    without_kwarg = seen["prompt"]
    await recruiter_critique(JobAnalysis(), "cv", "letter", evidence=None)
    with_none = seen["prompt"]
    assert without_kwarg == with_none
    assert "Candidate-supplied evidence" not in without_kwarg


def test_recruiter_prompt_forbids_em_dash():
    # Pinned to the actual instruction wording, not a bare "em dash" substring: a
    # prompt saying "em dashes are fine" would still contain "em dash" and pass a
    # substring-only check.
    assert "never use the em dash" in mod.RECRUITER_SYSTEM.lower()


def test_authenticity_prompt_forbids_em_dash():
    assert "never use the em dash" in mod.AUTHENTICITY_SYSTEM.lower()


def test_recruiter_prompt_separates_pack_quality_from_candidate_fit():
    s = mod.RECRUITER_SYSTEM.lower()
    assert "weak fit" in s or "poor fit" in s, "must address the weak-fit case explicitly"
    assert "not a reason to block" in s or "block nothing" in s, \
        "must forbid blocking a pack merely because the candidate is a poor match"
    # Tightened: the old assertion was `A or B` with B ("would you shortlist" not in
    # s) near-always true, so reintroducing "pass only packs you would shortlist"
    # would not fail it. Assert outright that "shortlist" is absent, which the
    # current prompt satisfies.
    assert "shortlist" not in s, "must not make shortlisting the pass criterion"


async def test_recruiter_can_pass_a_weak_fit_pack(monkeypatch):
    async def fake(system, prompt, timeout=180.0, model=None):
        return {"passed": True, "notes": ["Fit is weak: the ad wants large-org leadership. "
                                          "The pack itself presents the candidate honestly and well."]}
    monkeypatch.setattr(mod, "ask_json", fake)
    c = await recruiter_critique(JobAnalysis(), "cv", "letter")
    assert c.passed and c.notes


async def test_authenticity_evidence_reaches_prompt_as_confirmed_fact(monkeypatch):
    seen = {}
    async def fake(system, prompt, timeout=180.0, model=None):
        seen["prompt"] = prompt
        return {"deviations": [], "notes": []}
    monkeypatch.setattr(mod, "ask_json", fake)
    await authenticity_critique("master", "tailored", "letter",
                                evidence=["ROS/Gazebo simulation experience"])
    assert "Candidate-supplied evidence" in seen["prompt"]
    assert "treat as" in seen["prompt"] and "fact they have confirmed" in seen["prompt"]
    assert "ROS/Gazebo simulation experience" in seen["prompt"]


async def test_authenticity_no_evidence_block_when_absent_byte_identical(monkeypatch):
    seen = {}
    async def fake(system, prompt, timeout=180.0, model=None):
        seen["prompt"] = prompt
        return {"deviations": [], "notes": []}
    monkeypatch.setattr(mod, "ask_json", fake)
    await authenticity_critique("master", "tailored", "letter")
    without_kwarg = seen["prompt"]
    await authenticity_critique("master", "tailored", "letter", evidence=None)
    with_none = seen["prompt"]
    assert without_kwarg == with_none
    assert "Candidate-supplied evidence" not in without_kwarg


def test_authenticity_prompt_checks_the_headline():
    s = mod.AUTHENTICITY_SYSTEM.lower()
    assert "headline" in s, "the authenticity critic must inspect the headline claim"


async def test_unsupported_headline_is_overreach(monkeypatch):
    async def fake(system, prompt, timeout=180.0, model=None):
        return {"deviations": [
            {"text": "HEAD OF PHYSICAL AI", "classification": "overreach",
             "reason": "nothing in the experience section evidences Physical AI as the ad defines it"},
            {"text": "reordered skills", "classification": "supported", "reason": "ordering only"},
        ], "notes": []}
    monkeypatch.setattr(mod, "ask_json", fake)
    c = await authenticity_critique("master", "tailored", "letter")
    assert not c.passed and any("overreach" in n for n in c.notes)


# --- the recruiter verdict is computed, not asked for -------------------------

async def _recruit(monkeypatch, payload):
    async def fake(system, prompt, timeout=180.0, model=None):
        return payload
    monkeypatch.setattr(mod, "ask_json", fake)
    return await recruiter_critique(JobAnalysis(), "cv", "letter")


async def test_improvements_alone_pass_the_pack(monkeypatch):
    # The bug this replaces: the old prompt said to fail when relevant evidence was
    # missing or the ad's vocabulary absent. Both are always true to some degree against
    # a two-page CV, so the pass condition could never be met and five packs out of five
    # burned all three rounds for nothing.
    c = await _recruit(monkeypatch, {"notes": [
        {"text": "the top third spends prime space on weakly relevant material",
         "severity": "improvement"},
        {"text": "'sim-to-real' is absent although the record supports it",
         "severity": "improvement"},
    ]})
    assert c.passed
    assert len(c.notes) == 2
    assert not any(n.startswith("blocking:") for n in c.notes)


async def test_one_blocking_note_fails_the_pack(monkeypatch):
    c = await _recruit(monkeypatch, {"notes": [
        {"text": "the CV header says remote but the letter offers on-site", "severity": "blocking"},
        {"text": "more of the ad's vocabulary would help", "severity": "improvement"},
    ]})
    assert not c.passed
    assert c.notes[0].startswith("blocking:")
    assert "more of the ad's vocabulary" in c.notes[1]


async def test_a_pack_with_nothing_to_say_passes(monkeypatch):
    c = await _recruit(monkeypatch, {"notes": []})
    assert c.passed and c.notes == []


async def test_an_unrecognised_severity_is_treated_as_an_improvement(monkeypatch):
    # Fail-open here is deliberate and narrow: this critic judges presentation, while the
    # authenticity critic guards truth. A mislabelled note costs a weaker CV, never a
    # false one.
    c = await _recruit(monkeypatch, {"notes": [{"text": "something", "severity": "meh"}]})
    assert c.passed


async def test_blank_notes_are_dropped(monkeypatch):
    c = await _recruit(monkeypatch, {"notes": [
        {"text": "   ", "severity": "blocking"}, {"severity": "blocking"}]})
    assert c.passed and c.notes == []


async def test_the_old_note_shape_still_gets_its_own_verdict(monkeypatch):
    # A model answering with plain strings said something useful. Keep it, and use the
    # verdict it gave rather than passing the pack on a technicality.
    c = await _recruit(monkeypatch, {"passed": False, "notes": ["letter is generic"]})
    assert not c.passed and c.notes == ["letter is generic"]


def test_the_prompt_says_most_packs_have_no_blocking_notes():
    flat = " ".join(mod.RECRUITER_SYSTEM.split())
    assert "Most packs have no blocking notes and many improvements" in flat
    assert "calling them blocking would mean no pack ever ships" in flat
    assert '"blocking"' in flat and '"improvement"' in flat
