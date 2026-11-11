"""career.md: the single source of truth about the candidate.

Every prompt that judges, scores or writes about the candidate reads this file. It is read
at call time, so an edit takes effect on the next run without a restart, and it is plain
Markdown so it can be edited by hand or in the app. It lives in the data folder
(see jobagent/paths.py), never in the code.
"""
import re
from pathlib import Path

from jobagent.paths import career_path

# Set by tests to point at a scratch file; None means the data folder's career.md.
CAREER_PATH: Path | None = None

BLOCK_HEADER = (
    "\n\nTHE CANDIDATE'S CAREER RECORD. This is the source of truth about the candidate.\n"
    "Where this record and a CV disagree, this record is right. Anything stated here is\n"
    "real, confirmed experience and may be used. Anything NOT here is invention, however\n"
    "plausible, and must never appear.\n"
)


def _path() -> Path:
    return CAREER_PATH or career_path()


def load_career() -> str:
    """The record as written, or "" if there is none yet."""
    try:
        return _path().read_text(encoding="utf8")
    except FileNotFoundError:
        return ""


def has_career() -> bool:
    return bool(load_career().strip())


def save_career(text: str) -> None:
    """Replace the record. Written to a temp file and moved into place, so a failure
    mid-write cannot leave a truncated record."""
    text = text.strip()
    if not text:
        raise ValueError("refusing to save an empty career record")
    if "—" in text:
        raise ValueError("the career record may not contain the em dash character")
    path = _path()
    tmp = path.with_suffix(".writing")
    tmp.write_text(text + "\n", encoding="utf8")
    tmp.replace(path)


def career_block() -> str:
    """The record rendered for a prompt, or "" when there is nothing to add."""
    record = load_career()
    return f"{BLOCK_HEADER}{record}" if record.strip() else ""


def candidate_name() -> str:
    """The name in the record ("- Name: ..." or the title line), or "" if unknown."""
    record = load_career()
    m = re.search(r"^\s*[-*]\s*Name:\s*(.+)$", record, re.M)
    if m:
        return re.sub(r"\s*\(.*\)\s*$", "", m.group(1)).strip()
    m = re.search(r"^#\s*Career record:\s*(.+)$", record, re.M)
    return m.group(1).strip() if m else ""
