"""Recurring reviewer complaints: tied to their jobs, with one fix to approve."""
from jobagent.core import insights as ins
from jobagent.paths import rules_path


def rows():
    note = "The top third reads wrong for this ad: the summary leads with BI."
    return [{"application_id": 1, "title": "Head of AI", "company": "Acme", "note": note},
            {"application_id": 2, "title": "AI Director", "company": "Beta", "note": note}]


def test_a_pattern_names_the_jobs_it_came_from():
    [p] = ins.cluster_notes(rows())
    assert [(j["title"], j["company"]) for j in p["jobs"]] == [("AI Director", "Beta"), ("Head of AI", "Acme")]
    assert p["key"] == "The top third of the CV reads wrong for these ads|1,2"


async def test_a_proposal_is_written_once_and_a_dismissed_pattern_stays_hidden(monkeypatch):
    calls = []

    async def fake(system, prompt, model=None):
        calls.append(prompt)
        assert "Head of AI at Acme" in prompt
        return {"kind": "rule", "fix": "Open AI-lead summaries with the applied AI work.", "why": "Both are AI leadership roles."}
    monkeypatch.setattr(ins, "ask_json", fake)
    [p] = ins.cluster_notes(rows())
    first = await ins.propose_fix(p)
    assert await ins.propose_fix(p) == first and len(calls) == 1
    assert ins.open_patterns([p])[0]["proposal"]["fix"].startswith("Open AI-lead")
    ins.mark(p["key"], "dismissed")
    assert ins.open_patterns([p]) == []
    # The same complaint on a new job is worth showing again.
    [again] = ins.cluster_notes(rows() + [rows()[0] | {"application_id": 3}])
    assert ins.open_patterns([again])


def test_a_rule_lands_above_the_never_write_list():
    ins.add_rule("Open AI-lead summaries with the applied AI work.")
    ins.add_rule("Name MLOps tools in the skills line.")
    text = rules_path().read_text()
    assert text.index("## From reviewer notes") < text.index("## Never write")
    assert text.index("Name MLOps") < text.index("Open AI-lead")
