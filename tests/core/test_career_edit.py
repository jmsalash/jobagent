"""Folding new information into the golden source.

The record is the one thing every CV, letter and score is generated from, and it is the
only copy. So these tests are mostly about what the edit is not allowed to do.
"""
import pytest

from jobagent.core import career_edit as mod
from jobagent.core.career_edit import SYSTEM, apply_career_addition
from jobagent.core.llm import LLMError

CURRENT = ("# Career record\n\n### Northwind Robotics Ltd.\n- Dates: Jul 2018 – Oct 2019\n"
           "- Object detection with Faster R-CNN.\n" + "- Filler line to give it length.\n" * 20)


def _reply(monkeypatch, text):
    async def fake(system, prompt, timeout=180.0, model=None):
        return text
    monkeypatch.setattr(mod, "ask", fake)


async def test_the_addition_comes_back_folded_in(monkeypatch):
    folded = CURRENT + "- Also 6 DoF pose estimation of objects.\n"
    _reply(monkeypatch, folded)
    assert await apply_career_addition(CURRENT, "6 DoF pose estimation at Northwind Robotics") == folded.strip()


async def test_both_the_record_and_the_addition_reach_the_model(monkeypatch):
    seen = {}

    async def fake(system, prompt, timeout=180.0, model=None):
        seen["prompt"] = prompt
        return CURRENT + "- something\n"
    monkeypatch.setattr(mod, "ask", fake)

    await apply_career_addition(CURRENT, "I used CoppeliaSim at Northwind Robotics")
    assert "Faster R-CNN" in seen["prompt"]
    assert "CoppeliaSim" in seen["prompt"]


async def test_a_code_fence_is_stripped(monkeypatch):
    _reply(monkeypatch, "```markdown\n" + CURRENT + "- added\n```")
    out = await apply_career_addition(CURRENT, "something")
    assert out.startswith("# Career record")
    assert "```" not in out


async def test_a_much_shorter_record_is_refused(monkeypatch):
    # The failure this catches is silent data loss: a truncated answer proposing to
    # delete most of his career, in a file nothing else can restore it from.
    _reply(monkeypatch, "# Career record\n\n### Northwind Robotics Ltd.\n- Object detection.\n")
    with pytest.raises(ValueError, match="much shorter"):
        await apply_career_addition(CURRENT, "6 DoF pose estimation")


async def test_a_slightly_reflowed_record_is_accepted(monkeypatch):
    # Tightened whitespace is not data loss, and refusing it would make the feature
    # unusable for small corrections.
    _reply(monkeypatch, CURRENT.replace("\n\n", "\n"))
    assert await apply_career_addition(CURRENT, "a correction")


async def test_an_empty_record_is_refused(monkeypatch):
    _reply(monkeypatch, "   ")
    with pytest.raises(ValueError, match="empty"):
        await apply_career_addition(CURRENT, "something")


async def test_an_em_dash_is_refused(monkeypatch):
    _reply(monkeypatch, CURRENT + "- he worked there — for a year\n")
    with pytest.raises(ValueError, match="em dash"):
        await apply_career_addition(CURRENT, "something")


async def test_a_blank_addition_never_calls_the_model(monkeypatch):
    async def never(system, prompt, timeout=180.0, model=None):
        raise AssertionError("nothing to add, so nothing should be asked")
    monkeypatch.setattr(mod, "ask", never)
    with pytest.raises(ValueError, match="nothing to add"):
        await apply_career_addition(CURRENT, "   ")


async def test_a_model_failure_surfaces_rather_than_corrupting(monkeypatch):
    async def boom(system, prompt, timeout=180.0, model=None):
        raise LLMError("SDK down")
    monkeypatch.setattr(mod, "ask", boom)
    with pytest.raises(LLMError):
        await apply_career_addition(CURRENT, "something")


def test_the_prompt_forbids_the_edits_that_would_do_damage():
    flat = " ".join(SYSTEM.split())
    assert "Never remove or weaken anything already in the record" in flat
    assert "keep BOTH" in flat  # a contradiction is surfaced, never silently resolved
    assert "Do not embellish" in flat
    assert "NEVER use the em dash character" in flat


def test_the_prompt_has_no_em_dash():
    assert "—" not in SYSTEM


# --- what changed, rather than a whole file to eyeball -----------------------

def test_the_diff_reports_only_the_new_lines():
    from jobagent.core.career_edit import record_diff
    before = "# Career record\n\n### Northwind Robotics\n- Object detection.\n"
    after = "# Career record\n\n### Northwind Robotics\n- Object detection.\n- 6 DoF pose estimation.\n"
    d = record_diff(before, after)
    assert d["added"] == ["- 6 DoF pose estimation."]
    assert d["removed"] == []


def test_a_removal_is_reported_separately():
    # The prompt forbids removing anything, so a removal means the proposal is doing
    # something other than adding, and he has to see it before accepting.
    from jobagent.core.career_edit import record_diff
    d = record_diff("- kept\n- dropped\n", "- kept\n")
    assert d["removed"] == ["- dropped"]
    assert d["added"] == []


def test_blank_lines_are_not_reported_as_changes():
    from jobagent.core.career_edit import record_diff
    d = record_diff("a\n\nb\n", "a\n\n\nb\n")
    assert d["added"] == [] and d["removed"] == [] and d["duplicates"] == []


def test_an_identical_record_shows_no_change():
    from jobagent.core.career_edit import record_diff
    same = "# Career record\n- a fact\n"
    d = record_diff(same, same)
    assert d["added"] == [] and d["removed"] == [] and d["duplicates"] == []


def test_a_reflowed_paragraph_is_not_reported_as_a_deletion():
    # Extending a sentence rewraps the paragraph, which a line diff sees as one removal
    # and two additions. Reporting that as lost content would cry wolf on every ordinary
    # edit and teach him to ignore the warning that matters.
    from jobagent.core.career_edit import record_diff
    before = "React, Node.js, SQL, some C++. TensorFlow.js in the browser.\n"
    after = ("React, Node.js, SQL, some C++. TensorFlow.js in the browser. HTML canvas and\n"
             "plain JavaScript for the sales tool.\n")
    d = record_diff(before, after)
    assert d["removed"] == []
    assert any("HTML canvas" in line for line in d["added"])


def test_content_that_really_is_gone_still_reports():
    from jobagent.core.career_edit import record_diff
    before = "- Led a team of 11 developers.\n- Delivered 50+ reports.\n"
    after = "- Delivered 50+ reports and more besides.\n"
    d = record_diff(before, after)
    assert d["removed"] == ["- Led a team of 11 developers."]


# --- the record states facts, not notes about facts ---------------------------

@pytest.mark.parametrize("leak", [
    'Used "YoloVx" extensively (their own words), fine tuned on custom data.',
    "- Fine tuned YOLO models (he said).",
    "- Point cloud work (per the candidate, 2019).",
    "- Depth camera capture (newly added).",
    "- Simulation work (as he described it).",
])
async def test_a_record_that_annotates_itself_is_refused(monkeypatch, leak):
    # A real proposal came back reading: Used "YoloVx" extensively (their own words).
    # That is the model talking about its own source, in a file read as a plain statement
    # of what he has done.
    _reply(monkeypatch, CURRENT + leak + "\n")
    with pytest.raises(ValueError, match="commentary about the fact"):
        await apply_career_addition(CURRENT, "something")


@pytest.mark.parametrize("placeholder", [
    "- Fine tuned YOLO vX on custom data.",
    "- Used YOLO v.X for detection.",
    "- Ran YOLO vN in production.",
])
async def test_a_version_placeholder_is_refused(monkeypatch, placeholder):
    # "YOLO vX" means he does not remember which version. On a CV it reads as an
    # unfinished sentence.
    _reply(monkeypatch, CURRENT + placeholder + "\n")
    with pytest.raises(ValueError, match="placeholder"):
        await apply_career_addition(CURRENT, "I used YOLO vX at Motion AI")


async def test_a_real_version_number_is_left_alone(monkeypatch):
    _reply(monkeypatch, CURRENT + "- Vue.js v3 and TensorFlow 2.x in production.\n")
    assert "Vue.js v3" in await apply_career_addition(CURRENT, "Vue 3")


def test_the_prompt_forbids_annotation_intensifiers_and_placeholders():
    flat = " ".join(SYSTEM.split())
    assert "Write the fact, never a note about the fact" in flat
    assert '"(their own words)"' in flat
    assert "Do not add intensifiers they did not use" in flat
    assert 'write "YOLO"' in flat


def test_the_prompt_treats_the_candidate_as_the_authority_not_another_source():
    # He gave a fact that settled an existing conflict, and the proposal filed it as a
    # ninth conflict saying "all versions kept". He is not a fourth disagreeing document;
    # what he says about his own career is the answer.
    flat = " ".join(SYSTEM.split())
    assert "they are the authority on their own career" in flat
    assert "not a fourth version to file beside the others" in flat
    assert "REWRITE that entry to say they settled it and how" in flat
    # And the distinction it turns on has to be stated, or it collapses back.
    assert "Two documents disagree" in flat
    assert "THEY have just told you" in flat
    # Resolving must never mean quietly dropping what was there before.
    assert "Never silently delete an earlier reading" in flat


# --- saying the same thing twice ---------------------------------------------

CS = ("- Led a team of 11 developers. Ended up managing the Credit Risk Reporting team.\n"
      "- Delivered and improved 50+ credit-risk regulatory reports.\n")


def test_a_restatement_of_an_existing_line_is_flagged():
    # The real case: he added offshore-team detail and the proposal wrote "Managed the 11
    # BI developers" beside a line already saying "Led a team of 11 developers". Nothing
    # is lost, so no other check sees it, and it compounds on every later addition.
    from jobagent.core.career_edit import record_diff
    d = record_diff(CS, CS + "- Managed the 11 BI developers.\n")
    assert len(d["duplicates"]) == 1
    assert d["duplicates"][0]["added"] == "- Managed the 11 BI developers."
    assert "11 developers" in d["duplicates"][0]["existing"]


@pytest.mark.parametrize("line", [
    "- Also managed an 8-person offshore support team in Poland.",
    "- Mentored the offshore support team in Poland, 8 people.",
    "- Ran UAT cycles and stakeholder sign-off.",
])
def test_genuinely_new_detail_is_not_flagged(line):
    from jobagent.core.career_edit import record_diff
    assert record_diff(CS, CS + line + "\n")["duplicates"] == []


def test_an_exact_copy_is_flagged_outright():
    from jobagent.core.career_edit import record_diff
    d = record_diff(CS, CS + "- Led a team of 11 developers.\n")
    assert d["duplicates"][0]["already_said"] == 1.0


def test_a_short_fragment_is_not_worth_flagging():
    # Two or three words match too easily to mean anything.
    from jobagent.core.career_edit import record_diff
    assert record_diff(CS, CS + "- Python and SQL.\n")["duplicates"] == []


def test_the_prompt_says_to_extend_the_line_not_repeat_it():
    flat = " ".join(SYSTEM.split())
    assert "EXTEND the line that already covers the subject" in flat
    assert "it does not mean do not touch the sentence" in flat
    assert "it will say it three times the next time they add a detail" in flat
