import json
import re

from jobagent.core.analyze import JobAnalysis
from jobagent.core.evidence import evidence_block
from jobagent.core.career import candidate_name, career_block
from jobagent.core.llm import FAST, LONG_TIMEOUT, LLMError, ask
from jobagent.core.rules import banned_on_page, load_rules, rules_block

SYSTEM = """You write a cover letter for this candidate, in their own voice. Rules:
- 120-180 words. Short and human: informal, first person, the way they would write a note
  to people they would like to work with. It must read as written by them, never by a model.
- It must be about THIS company and THIS role. Read the ad: name, in your own words,
  something specific it says about what the company does, the product or the problem the
  role exists to solve, and link it to something concrete the candidate has done. A reader
  must not be able to send the same letter to another company. Never open with "I am
  applying", "I am writing to" or a restatement of the job title.
- Use at most two achievements, the ones closest to that problem, told plainly in a
  sentence or two each. Do NOT walk through the ad's requirements one by one, do not copy
  its sentences or buzzwords, and do not stack tool names: a short list of what they still
  do hands-on is the most technical it gets.
- Say nothing about the company that the ad does not say.
- No "not X but Y" or "rather than X" contrasts, no groups of three, no set-up lines
  such as "On 0 to 1, concretely:", no summary closer. End with one short line, for
  example that they would be glad to talk.
- Claims must be supported by the CV or the career record. The letter is the right place
  to reach for relevant experience the two-page CV had to leave out, provided the record
  states it. No invention, no superlatives, and no feelings or motives the record does not
  state.
- NEVER assert a diagnosis, cause, or technical judgment about a project unless that exact
  judgment appears in the CV or the career record. Describing what they built or did is
  fine; explaining why something succeeded or failed in a way neither states is invention.
- Never present a contract or freelance engagement as employment.
- Salutation: "Hi <company> team," naming the employer. When the ad is posted by a
  recruiting/staffing agency rather than the employer itself, do NOT address the letter
  to the agency by name. If the ad names the actual employer it is recruiting for, greet
  the team there. Otherwise use a neutral salutation such as "Hi team,".
- NEVER use the em dash character. Use commas, colons, parentheses, or " · ".
- No placeholder brackets. Sign off with "Best," and then the candidate's first name.
Return ONLY the letter text."""


# A letter that runs long or opens "I am applying for" reads as generated from its first
# line. Both are worth a redraft. Neither is worth losing a
# pack over, so unlike the hard rules they never make the draft fail.
MAX_WORDS = 200
AD_CHARS = 8000          # enough for any real ad; stops a scraped page from flooding the prompt
STOCK_OPENERS = ("i am applying", "i am writing to", "i'm applying", "i'm writing to",
                 "i would like to apply", "i wish to apply")


def _style_problems(text: str) -> list[str]:
    problems = []
    words = len(text.split())
    if words > MAX_WORDS:
        problems.append(f"{words} words, keep it to 120-180")
    paragraphs = [p.strip() for p in text.strip().split("\n\n") if p.strip()]
    # The first paragraph after the greeting, which is the line a reader judges it by.
    body = [p for p in paragraphs if not (len(p) < 60 and p.endswith(","))]
    first = body[0] if body else ""
    if first.lower().startswith(STOCK_OPENERS):
        problems.append('stock opener ("I am applying" and the like)')
    return problems


def _hard_violations(text: str) -> list[str]:
    violations = []
    if "—" in text:
        violations.append("em dash character present")
    leaked = banned_on_page().search(text)
    if leaked:
        violations.append(f"phrase not allowed: {leaked.group(0)!r}")
    return violations


def signoff_name() -> str:
    """How letters are signed: the writing rules' 'Sign cover letters as "..."' if they
    say, otherwise every name but the last in the record ("Ana María López" -> "Ana
    María")."""
    m = re.search(r'Sign cover letters as\s+"([^"]+)"', load_rules())
    if m:
        return m.group(1).strip()
    parts = candidate_name().split()
    return " ".join(parts[:-1]) if len(parts) > 1 else (parts[0] if parts else "")


# Closing lines, in the languages letters are written in.
CLOSING = re.compile(
    r"^\s*(best|best regards|kind regards|regards|warm regards|thanks|many thanks|cheers|sincerely"
    r"|un saludo|saludos|un cordial saludo|saludos cordiales|atentamente|cordialmente|un abrazo"
    r"|cordialement|bien à vous|bien cordialement|mit freundlichen grüßen|viele grüße|beste grüße"
    r"|cordiali saluti|distinti saluti|un caro saluto|met vriendelijke groet|vriendelijke groet"
    r"|atenciosamente|com os melhores cumprimentos|cumprimentos|salutacions|una salutació)[,.!]?\s*$", re.I)


def fix_signoff(letter: str) -> str:
    """Put the right name under the closing line. A model once signed a letter "Daniel":
    a name is not something to leave to a model. Works in any language: a letter that
    already ends with a closing and a name keeps its closing and gets the right name."""
    name = signoff_name()
    if not name or not letter or not letter.strip():
        return letter
    lines = letter.rstrip().split("\n")
    last = len(lines) - 1
    # A closing and a name on one line ("Best, Marco"): split it, right name below.
    m = re.match(r"^\s*(.+?),\s*(\S.{0,40})$", lines[last])
    if m and CLOSING.match(m.group(1) + ",") and len(m.group(2).split()) <= 4:
        return "\n".join(lines[:last] + [m.group(1) + ",", name]) + "\n"
    # A closing line directly at the end: the name goes under it.
    if CLOSING.match(lines[last]) or (lines[last].rstrip().endswith(",") and len(lines[last].split()) <= 6):
        return "\n".join(lines + [name]) + "\n"
    # A closing, then a short line: that line is the signature, whatever it says.
    if last >= 1:
        before = lines[last - 1].strip()
        is_closing = CLOSING.match(before) or (before.endswith(",") and len(before.split()) <= 6)
        looks_like_name = len(lines[last].split()) <= 4 and not lines[last].rstrip().endswith((".", ":", "?", "!"))
        if is_closing and looks_like_name:
            return "\n".join(lines[:last] + [name]) + "\n"
    return letter.rstrip() + f"\n\nBest,\n{name}\n"


def validate_writing_rules(text: str) -> list[str]:
    return _hard_violations(text) + _style_problems(text)


async def draft_cover_letter(
    analysis: JobAnalysis, cv_text: str, critique_notes: list[str] | None = None,
    evidence: list[str] | None = None, model: str | None = FAST, ad_text: str = "",
) -> str:
    # Stable parts first (record, rules, template), what changes per job last, so the
    # long shared prefix can be served from the prompt cache.
    prompt = career_block().lstrip() + rules_block()
    name = candidate_name()
    if name:
        prompt += f"\n\nThe candidate's name: {name}"
    prompt += (f"\n\nTailored CV text:\n{cv_text}\n\n"
               f"Job analysis:\n{json.dumps(analysis.to_dict(), indent=1)}")
    if ad_text.strip():
        prompt += f"\n\nThe job ad as posted:\n{ad_text.strip()[:AD_CHARS]}"
    if critique_notes:
        prompt += "\n\nCritic feedback to address:\n" + "\n".join(f"- {n}" for n in critique_notes)
    if evidence:
        prompt += evidence_block(evidence)
    letter = await ask(SYSTEM, prompt, timeout=LONG_TIMEOUT, model=model)
    violations = validate_writing_rules(letter)
    if violations:
        letter = await ask(SYSTEM, prompt + "\n\nYour previous draft violated: "
                           + "; ".join(violations) + "\nRedraft without these violations.",
                           timeout=LONG_TIMEOUT, model=model)
        violations = _hard_violations(letter)
        if violations:
            raise LLMError(f"cover letter violates writing rules after redraft: {violations}")
    return fix_signoff(letter.strip())
