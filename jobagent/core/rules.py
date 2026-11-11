"""Rules for every piece of generated text.

Two layers:
- general rules that hold for anyone, defined here: the words that make a CV read as
  machine-written, and the annotations a draft must never carry onto the page;
- the user's own rules, in data/writing-rules.md. That file is free text added to every
  prompt that writes, plus an optional "## Never write" list of phrases that are refused
  outright wherever they appear.
"""
import re

from jobagent.paths import rules_path

# Words and phrases screeners associate with machine-written CVs.
LLM_TELLS = re.compile(
    r"\b(?:spearhead\w*|leverag\w*|orchestrat\w*|passionate|proven track record|cutting[- ]edge"
    r"|seamless\w*|robust|synerg\w*|results[- ]driven|a testament to|fast[- ]paced)\b", re.I)

# A draft talking about its own sources, or a placeholder for something unknown. Both read
# as an unfinished document to anyone holding the page.
_ANNOTATIONS = (
    r"\((?:the candidate's |their |his |her )?own words\)"
    r"|\((?:the candidate|he|she|they) (?:said|says|states|reports|confirms)[^)]*\)"
    r"|\(per the candidate[^)]*\)"
    r"|\(newly added[^)]*\)"
    r"|\bv\.?[xXnN]\b"
)

DEFAULT_RULES = """# Writing rules

Rules for every CV, cover letter and profile text generated for you. They are added to
every prompt that writes. Edit freely.

- Never use the em dash character. Use commas, colons, parentheses or an en dash for
  date ranges.
- Never put a claim on a CV that the career record does not support.

## Never write

Phrases listed here are refused wherever they appear, one per line, for example a job
title you never want to be described with.
"""


def load_rules() -> str:
    try:
        return rules_path().read_text(encoding="utf8")
    except FileNotFoundError:
        return ""


def ensure_rules_file() -> None:
    p = rules_path()
    if not p.exists():
        p.write_text(DEFAULT_RULES, encoding="utf8")


def never_write() -> list[str]:
    """The phrases under "## Never write" in the user's rules file."""
    phrases, inside = [], False
    for line in load_rules().splitlines():
        if line.startswith("#"):
            inside = line.lstrip("#").strip().lower() == "never write"
            continue
        if inside:
            m = re.match(r"\s*[-*]\s+(.+)", line)
            if m:
                phrases.append(m.group(1).strip().strip('"'))
    return [p for p in phrases if p]


def banned_on_page() -> re.Pattern:
    """Everything that must never reach a finished CV or letter."""
    parts = [_ANNOTATIONS] + [r"\b" + re.escape(p) + r"\b" for p in never_write()]
    return re.compile("|".join(parts), re.I)


def rules_block() -> str:
    """The user's rules, for a prompt. Empty when there are none."""
    text = load_rules().strip()
    return f"\n\nTHE CANDIDATE'S OWN WRITING RULES (follow them):\n{text}" if text else ""
