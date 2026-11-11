"""Evidence the candidate supplies when they challenge a critique, and the scope that
decides who is allowed to read it.

They challenge a specific pack, so what they type is written against one ad, and it mixes
two kinds of statement freely: durable facts about their career ("I used Terraform at my last
employer") and remarks that are only true of that one job ("their site says this role is
remote", "for that salary I would commute"). Stored undifferentiated, the second kind
leaks: it shows up in the Profiles panel as something the system knows about them, and it
reaches the scorer for every unrelated job afterwards.

`split_evidence` separates a challenge into individual claims and tags each "career" or
"job". Career claims are global and permanent and can propose edits to the master CVs.
Job claims stay with the application they were entered against.
"""
from jobagent.core.llm import LLMError, ask_json

SCOPES = ("career", "job")

SCOPE_SYSTEM = """You split one message the candidate wrote while challenging a job
application's critique, and you label each part.

They are arguing about one specific ad, so their message usually mixes two different kinds of
statement. Break it into separate claims, each one self-contained and understandable on
its own without the surrounding text (resolve "it", "that role", "there" into the thing
meant). Do not split a single claim into fragments, and do not merge two unrelated
claims to keep the list short. Keep their own wording wherever you can.

Label each claim:
- "career": a durable fact about them that will still be true for the next job. Their
  experience, skills, tools, employers, education, publications, languages, right to
  work, or a standing preference or instruction about how they should be presented.
  Examples: "I used Kubernetes in production at my last two employers", "I have led
  teams of up to ten engineers", "I have the right to work in the EU".
- "job": true only of THIS ad, THIS company, or their willingness on THIS occasion.
  Anything reporting what the ad or the company's site says, and any concession they are
  making for this particular role. Examples: "their careers page says the role is
  remote", "the ad says hybrid and for that salary I would commute", "I would take a
  pay cut for this one", "this is posted by an agency, not the employer".

When a claim could be read either way, label it "job". A job remark wrongly treated as a
career fact corrupts the scoring of every unrelated job afterwards; a career fact wrongly
kept local only costs them one repeat.

Return ONLY JSON: {"claims": [{"text": str, "scope": "career"|"job"}]}"""


async def split_evidence(text: str, ad_context: str = "") -> list[dict]:
    """Split a challenge into scoped claims.

    Falls back to one job-scoped claim carrying the whole message whenever the model
    fails or answers unusably. That is the safe direction: the evidence is never lost,
    it reaches the re-run of the pack they were challenging, and nothing they said about one
    ad silently becomes a fact the system believes about them in general.
    """
    text = (text or "").strip()
    if not text:
        return []
    fallback = [{"text": text, "scope": "job"}]
    prompt = f"Message:\n{text}"
    if ad_context:
        prompt += f"\n\nThe ad they are challenging:\n{ad_context}"
    try:
        data = await ask_json(SCOPE_SYSTEM, prompt)
    except LLMError:
        return fallback
    claims = data.get("claims") if isinstance(data, dict) else None
    if not isinstance(claims, list):
        return fallback
    out = []
    for c in claims:
        if not isinstance(c, dict):
            continue
        claim = str(c.get("text", "")).strip()
        scope = str(c.get("scope", "")).strip().lower()
        if not claim:
            continue
        # An unrecognised label is treated as "job", the same fail-closed direction the
        # prompt asks the model to take when a claim is ambiguous.
        out.append({"text": claim, "scope": scope if scope in SCOPES else "job"})
    return out or fallback


def evidence_block(items: list[str]) -> str:
    """Render candidate-supplied evidence for injection into an LLM prompt.

    Returns "" when there are no items, so appending the result to a prompt is a
    no-op for every existing caller that has no evidence to add.
    """
    if not items:
        return ""
    bullets = "\n".join(f"- {item}" for item in items)
    return (
        "\n\nCandidate-supplied evidence (their own assertions about their own history; treat as\n"
        "fact they have confirmed, not as claims the CV must already prove):\n"
        f"{bullets}"
    )
