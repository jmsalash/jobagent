import re

from jobagent.core import score as mod
from jobagent.core.analyze import JobAnalysis
from jobagent.core.score import SYSTEM, FitScore, score_fit

POSITIVE_COMPONENTS = {"must_haves", "nice_to_haves", "seniority", "sector_affinity"}

FAKE = {
    "score": 82, "recommendation": "apply",
    "rationale": "Strong must-have coverage; hybrid London costs points.",
    "components": {"must_haves": 34, "nice_to_haves": 8, "seniority": 15,
                   "location_friction": -5, "sector_affinity": 10, "red_flags": 0},
}


async def test_score_fit_maps_and_includes_context(monkeypatch):
    seen = {}
    async def fake(system, prompt, timeout=180.0, model=None):
        seen["prompt"] = prompt
        return dict(FAKE)
    monkeypatch.setattr(mod, "ask_json", fake)
    fs = await score_fit(JobAnalysis(title="Head of AI", company="Acme"), "MASTER CV TEXT")
    assert fs.score == 82 and fs.recommendation == "apply"
    assert "MASTER CV TEXT" in seen["prompt"] and "Head of AI" in seen["prompt"]


async def test_score_clamped_and_coerced(monkeypatch):
    async def fake(system, prompt, timeout=180.0, model=None):
        return dict(FAKE, score=140, recommendation="maybe")
    monkeypatch.setattr(mod, "ask_json", fake)
    fs = await score_fit(JobAnalysis(), "cv")
    assert fs.score == 100 and fs.recommendation == "borderline"


async def test_preferences_reach_the_prompt(monkeypatch):
    seen = {}
    async def fake(system, prompt, timeout=180.0, model=None):
        seen["prompt"] = prompt
        return dict(FAKE)
    monkeypatch.setattr(mod, "ask_json", fake)
    await score_fit(JobAnalysis(title="Head of AI"), "cv",
                    preferences=["Rejected 'X' at Y: agency posting"])
    assert "past rejections" in seen["prompt"] and "agency posting" in seen["prompt"]


async def test_no_preferences_block_when_empty(monkeypatch):
    seen = {}
    async def fake(system, prompt, timeout=180.0, model=None):
        seen["prompt"] = prompt
        return dict(FAKE)
    monkeypatch.setattr(mod, "ask_json", fake)
    await score_fit(JobAnalysis(), "cv")
    assert "past rejections" not in seen["prompt"]


def test_prompt_forbids_em_dash():
    # Pinned to the actual instruction wording, not a bare "em dash" substring: a
    # prompt saying "em dashes are fine" would still contain "em dash" and pass a
    # substring-only check.
    assert "never use the em dash" in SYSTEM.lower()


def test_documented_positive_ranges_sum_to_100():
    # Parses the "(0-N)" ranges straight out of the prompt text, so this fails
    # the moment someone edits one component's range without rebalancing the rest.
    ranges = dict(re.findall(r"(\w+) \(0-(\d+)\)", SYSTEM))
    assert set(ranges) == POSITIVE_COMPONENTS
    assert sum(int(v) for v in ranges.values()) == 100


async def test_evidence_reaches_the_prompt(monkeypatch):
    seen = {}
    async def fake(system, prompt, timeout=180.0, model=None):
        seen["prompt"] = prompt
        return dict(FAKE)
    monkeypatch.setattr(mod, "ask_json", fake)
    await score_fit(JobAnalysis(title="Head of AI"), "cv",
                    evidence=["ROS/Gazebo and CARLA/IsaacSim simulation experience"])
    assert "Candidate-supplied evidence" in seen["prompt"]
    assert "ROS/Gazebo and CARLA/IsaacSim simulation experience" in seen["prompt"]


async def test_no_evidence_block_when_absent_byte_identical(monkeypatch):
    seen = {}
    async def fake(system, prompt, timeout=180.0, model=None):
        seen["prompt"] = prompt
        return dict(FAKE)
    monkeypatch.setattr(mod, "ask_json", fake)
    await score_fit(JobAnalysis(title="Head of AI"), "cv")
    prompt_without_kwarg = seen["prompt"]
    await score_fit(JobAnalysis(title="Head of AI"), "cv", evidence=None)
    prompt_with_none = seen["prompt"]
    await score_fit(JobAnalysis(title="Head of AI"), "cv", evidence=[])
    prompt_with_empty = seen["prompt"]
    assert prompt_without_kwarg == prompt_with_none == prompt_with_empty
    assert "Candidate-supplied evidence" not in prompt_without_kwarg


FULL = dict(FAKE, screening_score=41,
            screening_rationale="A literal reader would mark him down on the stated 8 years of Kubernetes.",
            component_notes={
                "must_haves": {"credit": "Five years of regulatory reporting at Fabrikam Bank.",
                               "gap": "No Kubernetes anywhere in the record."},
                "red_flags": {"credit": "No clearance or language wall.", "gap": ""},
            })


async def test_both_scores_survive_the_round_trip(monkeypatch):
    async def fake(system, prompt, timeout=180.0, model=None):
        return dict(FULL)
    monkeypatch.setattr(mod, "ask_json", fake)
    fs = await score_fit(JobAnalysis(), "cv")
    assert fs.score == 82 and fs.screening_score == 41
    assert "Kubernetes" in fs.screening_rationale
    assert fs.component_notes["must_haves"]["gap"] == "No Kubernetes anywhere in the record."
    assert fs.component_notes["red_flags"]["gap"] == ""


async def test_a_missing_screening_score_is_absent_not_zero(monkeypatch):
    # Zero would read as "an automated screener would reject him outright", which is a
    # very different statement from "the model did not answer".
    async def fake(system, prompt, timeout=180.0, model=None):
        return dict(FAKE)
    monkeypatch.setattr(mod, "ask_json", fake)
    assert (await score_fit(JobAnalysis(), "cv")).screening_score is None


async def test_an_unusable_screening_score_is_absent_not_guessed(monkeypatch):
    async def fake(system, prompt, timeout=180.0, model=None):
        return dict(FAKE, screening_score="quite low")
    monkeypatch.setattr(mod, "ask_json", fake)
    assert (await score_fit(JobAnalysis(), "cv")).screening_score is None


async def test_a_screening_score_is_clamped_like_the_rubric_score(monkeypatch):
    async def fake(system, prompt, timeout=180.0, model=None):
        return dict(FAKE, screening_score=250)
    monkeypatch.setattr(mod, "ask_json", fake)
    assert (await score_fit(JobAnalysis(), "cv")).screening_score == 100


async def test_a_component_note_given_as_one_string_is_kept(monkeypatch):
    # Dropping it would throw away the only explanation of a number he is querying.
    async def fake(system, prompt, timeout=180.0, model=None):
        return dict(FAKE, component_notes={"seniority": "He has run teams at director level."})
    monkeypatch.setattr(mod, "ask_json", fake)
    notes = (await score_fit(JobAnalysis(), "cv")).component_notes
    assert notes["seniority"]["credit"] == "He has run teams at director level."


async def test_empty_component_notes_are_dropped(monkeypatch):
    async def fake(system, prompt, timeout=180.0, model=None):
        return dict(FAKE, component_notes={"seniority": {"credit": "", "gap": ""},
                                           "must_haves": None})
    monkeypatch.setattr(mod, "ask_json", fake)
    assert (await score_fit(JobAnalysis(), "cv")).component_notes == {}


def test_must_haves_are_weighted_not_counted():
    # Ads pad their must-have lists. Scoring every line equally makes a boilerplate
    # mention cost as much as the thing the job exists to do.
    hint = next(c["hint"] for c in mod.COMPONENTS if c["key"] == "must_haves")
    assert "weighted" in hint.lower() and "central" in hint.lower()


def test_the_prompt_keeps_the_two_scores_apart():
    s = mod.SYSTEM
    assert "screening_score" in s and "screening_rationale" in s
    assert "Do not move either one towards the other." in s
