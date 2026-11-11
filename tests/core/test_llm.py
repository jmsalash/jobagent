import asyncio

import pytest
from jobagent.core import critics, llm
from jobagent.core.analyze import JobAnalysis
from jobagent.core.llm import LLMError, ask, ask_json


async def test_ask_returns_text(monkeypatch):
    async def fake(system, prompt, model=None):
        return "hello"
    monkeypatch.setattr(llm, "_query", fake)
    assert await ask("sys", "hi") == "hello"


async def test_ask_retries_once_then_raises(monkeypatch):
    calls = []
    async def fake(system, prompt, model=None):
        calls.append(1)
        raise RuntimeError("boom")
    monkeypatch.setattr(llm, "_query", fake)
    with pytest.raises(LLMError):
        await ask("sys", "hi")
    assert len(calls) == 2


async def test_ask_json_strips_fences(monkeypatch):
    async def fake(system, prompt, model=None):
        return '```json\n{"a": 1}\n```'
    monkeypatch.setattr(llm, "_query", fake)
    assert await ask_json("sys", "hi") == {"a": 1}


async def test_ask_json_repair_round(monkeypatch):
    outputs = iter(["not json at all", '{"fixed": true}'])
    async def fake(system, prompt, model=None):
        return next(outputs)
    monkeypatch.setattr(llm, "_query", fake)
    assert await ask_json("sys", "hi") == {"fixed": True}


@pytest.mark.live
async def test_live_roundtrip():
    out = await ask("You are terse.", "Reply with the single word: pong")
    assert "pong" in out.lower()


async def test_a_timeout_says_it_timed_out_rather_than_nothing(monkeypatch):
    # asyncio.TimeoutError carries no message, so f"{e}" rendered the whole failure as
    # "LLM call failed after retry: " and nothing else. That empty tail hid a real
    # pipeline failure: a long call was going over its budget and the error could
    # not say so.
    async def never_answers(system, prompt, model=None):
        await asyncio.sleep(10)
    monkeypatch.setattr(llm, "_query", never_answers)

    with pytest.raises(llm.LLMError) as e:
        await llm.ask("s", "p", timeout=0.01)
    assert "no response within 0s, twice" in str(e.value)


async def test_a_failure_with_no_message_still_names_its_type(monkeypatch):
    async def blows_up(system, prompt, model=None):
        raise RuntimeError()
    monkeypatch.setattr(llm, "_query", blows_up)

    with pytest.raises(llm.LLMError) as e:
        await llm.ask("s", "p")
    assert "RuntimeError" in str(e.value)


async def test_the_writing_calls_get_more_than_the_default_budget(monkeypatch):
    # Calls that generate long answers get the long budget.
    assert llm.LONG_TIMEOUT > llm.DEFAULT_TIMEOUT

    seen = {}

    async def record(system, prompt, timeout=None, model=None):
        seen[system[:20]] = timeout
        return {}
    monkeypatch.setattr(critics, "ask_json", record)
    await critics.recruiter_critique(JobAnalysis.from_dict({}), "cv", "letter")
    assert list(seen.values()) == [llm.LONG_TIMEOUT]


def test_searches_run_on_their_own_cheap_model(monkeypatch):
    monkeypatch.delenv("JOBAGENT_SEARCH_MODEL", raising=False)
    assert llm.model(llm.SEARCH) == "haiku"
    monkeypatch.setenv("JOBAGENT_SEARCH_MODEL", "sonnet")
    assert llm.model(llm.SEARCH) == "sonnet"
    assert llm.model() == llm.DEFAULT_MODEL or llm.model() == llm.os.environ.get("JOBAGENT_MODEL")


def test_effort_is_low_unless_set(monkeypatch):
    for k in ("JOBAGENT_EFFORT", "JOBAGENT_EFFORT_WRITE", "JOBAGENT_EFFORT_REVIEW"):
        monkeypatch.delenv(k, raising=False)
    assert llm.effort() == "low" and llm.effort("review") == "low"
    monkeypatch.setenv("JOBAGENT_EFFORT", "high")
    monkeypatch.setenv("JOBAGENT_EFFORT_REVIEW", "default")
    assert llm.effort() == "high" and llm.effort("review") is None
