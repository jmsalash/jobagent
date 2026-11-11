"""Single touchpoint for the Claude Agent SDK. Everything else mocks `_query`."""
import asyncio
import json
import os
import re


MAX_TURNS = 6

# Named explicitly rather than left to the CLI default, so the same ad is not scored by
# two different models on two different days. Judgement and writing get the strongest
# model; review and letters use a faster one, which is where most of the wall-clock time
# of a CV went. Override with JOBAGENT_MODEL / JOBAGENT_FAST_MODEL (read at call time).
DEFAULT_MODEL = "opus"
DEFAULT_FAST_MODEL = "sonnet"
DEFAULT_SEARCH_MODEL = "haiku"
DEFAULT_REVIEW_MODEL = "haiku"
FAST = "fast"          # cover letters
# Saved searches read and score every ad they fetch, so they run on the cheapest model.
SEARCH = "search"
# Reviews and picking phrases from the phrase bank: judging and choosing, not writing.
REVIEW = "review"


def model(kind: str | None = None) -> str:
    if kind == FAST:
        return os.environ.get("JOBAGENT_FAST_MODEL", "").strip() or DEFAULT_FAST_MODEL
    if kind == SEARCH:
        return os.environ.get("JOBAGENT_SEARCH_MODEL", "").strip() or DEFAULT_SEARCH_MODEL
    if kind == REVIEW:
        return os.environ.get("JOBAGENT_REVIEW_MODEL", "").strip() or DEFAULT_REVIEW_MODEL
    return os.environ.get("JOBAGENT_MODEL", "").strip() or DEFAULT_MODEL


# How long a call may take before it is abandoned. The short budget suits the calls that
# read something and answer in a few hundred tokens. The long one is for the calls that
# WRITE: a full tailoring plan with a cover letter beside it measured 133s and 10,871
# output tokens on a real ad, which left the old flat 180s ceiling a 26% margin. Round
# two of the critic loop, which carries the round-one critiques as well, went over it and
# the pack died at step 7 of 10 after eleven minutes. Generation time scales with output
# tokens, so the writing calls get room and the reading calls stay quick to fail.
DEFAULT_TIMEOUT = 180.0
LONG_TIMEOUT = 600.0


class LLMError(Exception):
    pass


DEFAULT_EFFORT = "low"


def effort(kind: str | None = None) -> str | None:
    """Reasoning effort per stage (low, medium, high, xhigh, max), or None for the model's
    default. Hidden reasoning is most of what a CV costs, so this is the main cost lever.
    JOBAGENT_EFFORT_<STAGE> (WRITE, FAST, REVIEW, SEARCH) wins over JOBAGENT_EFFORT.
    Unset means low: in side-by-side runs it cost about half as much for the same quality.
    "default" leaves the choice to the model."""
    stage = (kind or "write").upper()
    value = (os.environ.get(f"JOBAGENT_EFFORT_{stage}", "").strip()
             or os.environ.get("JOBAGENT_EFFORT", "").strip() or DEFAULT_EFFORT)
    return None if value.lower() == "default" else value


async def _query(system: str, prompt: str, model_kind: str | None = None) -> str:
    from claude_agent_sdk import AssistantMessage, ClaudeAgentOptions, ResultMessage, TextBlock, query

    # No tools are allowed, so extra turns cannot start a tool loop; the headroom
    # only lets a long answer finish instead of failing on "maximum number of turns".
    # Only the user's own settings, never this project's: the project's settings start
    # the web app when someone opens Claude Code here, and every model call jobagent
    # makes is itself a Claude Code session in this folder. Loading them opened a browser
    # tab per call. JOBAGENT_BACKGROUND tells scripts/start.sh the same thing.
    options = ClaudeAgentOptions(system_prompt=system, max_turns=MAX_TURNS, allowed_tools=[],
                                 model=model(model_kind), setting_sources=["user"],
                                 env={"JOBAGENT_BACKGROUND": "1"}, effort=effort(model_kind))
    chunks: list[str] = []
    result: str | None = None
    async for message in query(prompt=prompt, options=options):
        if isinstance(message, AssistantMessage):
            for block in message.content:
                if isinstance(block, TextBlock):
                    chunks.append(block.text)
        elif isinstance(message, ResultMessage):
            if getattr(message, "usage", None):
                USAGE.append(dict(message.usage))
            if getattr(message, "result", None):
                result = message.result
    text = result if result is not None else "".join(chunks)
    if not text.strip():
        raise LLMError("empty response from Agent SDK")
    return text


# Set by _query on every call, so a run can be costed from what actually happened rather
# than from arithmetic over prompt lengths. A call carries roughly thirty thousand tokens
# of scaffolding whatever is in it, which is why the number of calls matters far more than
# the size of any one prompt.
USAGE: list[dict] = []


def usage_summary(reset: bool = False) -> dict:
    calls = len(USAGE)
    total = sum(u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0)
                + u.get("cache_read_input_tokens", 0) for u in USAGE)
    cached = sum(u.get("cache_read_input_tokens", 0) for u in USAGE)
    out = sum(u.get("output_tokens", 0) for u in USAGE)
    summary = {"calls": calls, "input_tokens": total, "cache_read_tokens": cached,
               "output_tokens": out,
               "cache_hit_rate": round(cached / total, 3) if total else 0.0}
    if reset:
        USAGE.clear()
    return summary


async def ask(system: str, prompt: str, timeout: float | None = None,
              model: str | None = None) -> str:
    timeout = DEFAULT_TIMEOUT if timeout is None else timeout
    last: Exception | None = None
    for _ in range(2):  # one retry per spec
        try:
            return await asyncio.wait_for(_query(system, prompt, model), timeout=timeout)
        except Exception as e:  # noqa: BLE001 - SDK raises varied types; all mean "retry once"
            last = e
    raise LLMError(f"LLM call failed after retry: {_describe(last, timeout)}")


def _describe(e: Exception | None, timeout: float) -> str:
    """What went wrong, in words. asyncio.TimeoutError carries no message at all, so the
    obvious f"{e}" produced "LLM call failed after retry: " and nothing else: the one
    failure mode the pipeline actually hits was the one it could not name."""
    if isinstance(e, (asyncio.TimeoutError, TimeoutError)):
        return f"no response within {timeout:.0f}s, twice"
    text = str(e or "").strip()
    return f"{type(e).__name__}: {text}" if text else type(e).__name__


def _extract_json(text: str) -> dict | list:
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, flags=re.S)
    if fence:
        text = fence.group(1).strip()
    return json.loads(text)


async def ask_json(system: str, prompt: str, timeout: float | None = None,
                   model: str | None = None) -> dict | list:
    text = await ask(system, prompt, timeout, model)
    try:
        return _extract_json(text)
    except (json.JSONDecodeError, ValueError):
        repair = (
            "Return ONLY valid JSON, no prose, no markdown fences. "
            f"Your previous output was not valid JSON:\n{text[:2000]}"
        )
        text = await ask(system, repair, timeout, model)
        try:
            return _extract_json(text)
        except (json.JSONDecodeError, ValueError) as e:
            raise LLMError(f"unparseable JSON after repair round: {e}") from e
