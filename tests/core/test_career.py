import pytest

from jobagent.core import career as mod
from jobagent.core import critics as critics_mod
from jobagent.core import letters as letters_mod
from jobagent.core import score as score_mod
from jobagent.core.analyze import JobAnalysis
from jobagent.core.career import candidate_name, career_block, has_career, load_career, save_career

RECORD = """# Career record: Alex Example

## Identity
- Name: Alex Example (Alex)
- Location: Lisbon, Portugal

## Roles
### Data Engineer · Acme Analytics
- Dates: Jan 2020 – Present
- Built the data platform for 40 analysts.
"""

FIT = {"score": 70, "recommendation": "apply", "rationale": "ok", "components": {}}


@pytest.fixture
def record(monkeypatch, tmp_path):
    path = tmp_path / "career.md"
    path.write_text(RECORD, encoding="utf8")
    monkeypatch.setattr(mod, "CAREER_PATH", path)
    return path


def test_the_record_lives_in_the_data_folder_by_default():
    # conftest points JOBAGENT_DATA at a scratch folder for every test
    assert mod._path().parent.name == "data"
    assert not has_career()


def test_a_missing_record_degrades_instead_of_breaking(monkeypatch, tmp_path):
    monkeypatch.setattr(mod, "CAREER_PATH", tmp_path / "gone.md")
    assert load_career() == "" and career_block() == "" and candidate_name() == ""


def test_the_block_says_the_record_is_the_boundary(record):
    block = career_block()
    assert "source of truth" in block and RECORD in block


def test_the_name_comes_from_the_identity_line(record):
    assert candidate_name() == "Alex Example"


def test_saving_replaces_the_record(record):
    save_career("# New record\n\n- fact")
    assert load_career() == "# New record\n\n- fact\n"


@pytest.mark.parametrize("bad", ["", "   \n"])
def test_an_empty_record_is_refused(record, bad):
    with pytest.raises(ValueError):
        save_career(bad)


def test_an_em_dash_is_refused(record):
    with pytest.raises(ValueError):
        save_career("one — two")
    assert "Alex Example" in load_career()


async def _score(): await score_mod.score_fit(JobAnalysis(title="Data Lead"), "template text")
async def _recruiter(): await critics_mod.recruiter_critique(JobAnalysis(), "cv", "letter")
async def _authenticity(): await critics_mod.authenticity_critique("template", "tailored", "letter")
async def _letter(): await letters_mod.draft_cover_letter(JobAnalysis(), "cv text")


READERS = [
    ("score_fit", score_mod, "ask_json", FIT, _score),
    ("recruiter_critique", critics_mod, "ask_json", {"notes": []}, _recruiter),
    ("authenticity_critique", critics_mod, "ask_json", {"deviations": [], "notes": []}, _authenticity),
    ("draft_cover_letter", letters_mod, "ask", "Hi team,\n\nA clean letter.\n\nBest,\nAlex", _letter),
]


def _capture(monkeypatch, module, fn_name, reply):
    seen = {}

    async def fake(system, prompt, timeout=180.0, model=None):
        seen["prompt"] = prompt
        return reply

    monkeypatch.setattr(module, fn_name, fake)
    return seen


@pytest.mark.parametrize("label,module,fn_name,reply,invoke", READERS, ids=[r[0] for r in READERS])
async def test_every_prompt_about_the_candidate_reads_the_record(
    label, module, fn_name, reply, invoke, monkeypatch, record
):
    seen = _capture(monkeypatch, module, fn_name, reply)
    await invoke()
    assert RECORD in seen["prompt"], f"{label} never sees the career record"


@pytest.mark.parametrize("label,module,fn_name,reply,invoke", READERS, ids=[r[0] for r in READERS])
async def test_an_absent_record_leaves_the_prompt_alone(
    label, module, fn_name, reply, invoke, monkeypatch, tmp_path
):
    monkeypatch.setattr(mod, "CAREER_PATH", tmp_path / "gone.md")
    seen = _capture(monkeypatch, module, fn_name, reply)
    await invoke()
    assert "source of truth" not in seen["prompt"]
