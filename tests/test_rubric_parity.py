"""The rubric exists in two languages. This is what stops them drifting.

Python scores against `score.COMPONENTS`; the page labels every bar from the copy in
RubricBar.jsx (used until /api/rubric answers, so a slow fetch never leaves a number
without its maximum). If someone rebalances the rubric in Python and forgets the JSX, the
page silently tells him a 29 is out of the wrong number, which is the exact confusion
this whole display was written to end.
"""
import json
import re
from pathlib import Path

from jobagent.core.score import COMPONENTS, POSITIVE_KEYS, SYSTEM

RUBRIC_JSX = Path(__file__).parent.parent / "jobagent/web/frontend/src/RubricBar.jsx"


def _jsx_components() -> list[dict]:
    block = re.search(r"export const COMPONENTS = \[(.*?)\n\]", RUBRIC_JSX.read_text(), re.S)
    assert block, "RubricBar.jsx no longer exports a COMPONENTS array"
    out = []
    for row in re.findall(r"\{([^}]*)\}", block.group(1)):
        d = {}
        for key, text, num in re.findall(r"(\w+):\s*(?:'([^']*)'|(-?\d+))", row):
            d[key] = int(num) if num else text
        out.append(d)
    return out


def test_the_page_and_the_scorer_agree_on_every_component():
    jsx = _jsx_components()
    assert [c["key"] for c in jsx] == [c["key"] for c in COMPONENTS]
    for a, b in zip(jsx, COMPONENTS):
        assert (a["min"], a["max"]) == (b["min"], b["max"]), a["key"]
        assert a["label"] == b["label"], a["key"]


def test_the_positive_components_still_sum_to_100():
    # The score is presented as out of 100. If the positives stop summing to 100, every
    # score silently changes meaning.
    assert sum(c["max"] for c in COMPONENTS if c["min"] == 0) == 100
    assert POSITIVE_KEYS == ["must_haves", "nice_to_haves", "seniority", "sector_affinity"]


def test_the_prompt_is_generated_from_the_same_table():
    # Not asserted by parsing prose: the prompt IS built from COMPONENTS, so every
    # component's range has to appear in it.
    for c in COMPONENTS:
        span = f"{c['min']} to {c['max']}" if c["min"] < 0 else f"0-{c['max']}"
        assert f"{c['key']} ({span})" in SYSTEM


def test_the_prompt_asks_for_both_halves_of_every_component_note():
    assert '"credit"' in SYSTEM and '"gap"' in SYSTEM
    assert "component_notes" in SYSTEM
    assert "never use the em dash" in SYSTEM.lower()
    assert "—" not in SYSTEM


def test_the_api_serves_the_same_table(tmp_path):
    from fastapi.testclient import TestClient

    from jobagent.web.app import create_app

    client = TestClient(create_app(tmp_path / "t.db", tmp_path / "out"))
    served = client.get("/api/rubric").json()["components"]
    assert [c["key"] for c in served] == [c["key"] for c in COMPONENTS]
    assert json.dumps(served, sort_keys=True) == json.dumps(COMPONENTS, sort_keys=True)
