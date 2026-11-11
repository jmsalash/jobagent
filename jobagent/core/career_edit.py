"""Folding new information into career.md by describing it, rather than editing the file.

The record is the one thing everything else is judged against, so this never writes. It
returns a proposed version for them to read and accept, which is the same
propose-then-approve shape the master CV edits use, for the same reason: a wrong edit here
would not surface until a CV came out wrong weeks later.
"""
import difflib

import re

from jobagent.core.llm import ask

# Commentary about a fact, rather than the fact. The record is read as a plain statement
# of what they have done, and a real proposal came back saying: Used "YoloVx" extensively
# (their own words). Every part of that was wrong, and this catches the annotation.
_META_NOTE = re.compile(
    r"\((?:their |the candidate's |candidate's )?own words\)"
    r"|\((?:he|the candidate) (?:said|says|states|reports|confirms)[^)]*\)"
    r"|\(per the candidate[^)]*\)"
    r"|\(newly added[^)]*\)"
    r"|\(as (?:he |the candidate )?(?:told|described)[^)]*\)", re.I)

# "YOLO vX" means they do not remember which version. Copied through, it reads on a CV
# as an unfinished sentence.
_VERSION_PLACEHOLDER = re.compile(r"\bv\.?[xXnN]\b")

SYSTEM = """You maintain one Markdown file: the candidate's career record. It is
the golden source, the single place that is true about them, and every CV, cover letter and
fit score is generated from it.

You are given the current record and something new they have said about themselves. Return the
COMPLETE updated record.

Rules, in order of importance:
1. Never remove or weaken anything already in the record. This is the only copy.
   When something already in the record disagrees with the new information, what you do
   depends on WHO disagrees:
   - Two documents disagree (the Full CV against a master, say, or a date recorded twice):
     keep BOTH and add a line under "Conflicts found in the merge, unresolved" naming the
     disagreement. You do not get to decide which document is right.
   - THEY have just told you: they are the authority on their own career, and what they say is not
     a fourth version to file beside the others. It is the answer. Write the fact into the
     role it belongs to. If it settles an entry in the conflicts list, REWRITE that entry
     to say they settled it and how, rather than adding a new one saying all versions are
     kept. Say what the old readings were, since they may want to know what they overrode.
   - They have told you something adjacent but not actually settled it (new detail that could
     be the same thing described differently, or could be a second thing): keep both and
     say precisely what is still open, so they know what question to answer.
   Never silently delete an earlier reading in any of these cases. Resolving means the
   entry records the resolution, not that the history disappears.
2. File the new information where it belongs: under the role it happened in, in the right
   skills paragraph, or as a new role section if it is genuinely a new one. Do not append
   an undigested block at the end.
   EXTEND the line that already covers the subject rather than adding a second line beside
   it. "Never remove or weaken" means do not lose content; it does not mean do not touch
   the sentence. A record that already says "Led a team of 11 developers" and gains
   "Managed the 11 BI developers" now says the same thing twice, and it will say it three
   times the next time they add a detail. Read the surrounding lines before you write:
   if one of them is about this, that is the line to grow.
3. Add only what they actually said. Do not embellish, do not infer a date, a team size, a
   job title or a technology they did not name. Do not add intensifiers they did not use:
   "extensively", "deep expertise", "expert in" and the like are claims, not facts, and
   they are the first thing a recruiter discounts.
4. Write the fact, never a note about the fact. The record is read as a statement of what
   they have done, so it contains no commentary about where a line came from: never
   "(their own words)", "(they said)", "(per the candidate)", "(newly added)" or any
   equivalent. If you cannot state something plainly, state it plainly and briefly.
5. Where they name a version loosely, record the plain name. "YOLO vX", "YOLO v.x" or
   "some version of YOLO" all mean they do not remember which, so write "YOLO". Never
   copy a placeholder like "vX" through: on a CV it reads as an unfinished sentence.
6. Keep the file's existing structure, heading levels and ordering exactly. The result must
   read as the same document with something added, not as a rewrite.
7. NEVER use the em dash character anywhere. Use " · " as a separator, an en dash for date
   ranges, and commas, colons or parentheses in prose.

Return ONLY the complete Markdown file. No preamble, no explanation, no code fence."""


async def apply_career_addition(current: str, addition: str) -> str:
    """The record with the new information folded in. Never saved by this function.

    Raises ValueError when the model returns something that would damage the record:
    empty, em-dashed, or dramatically shorter than what it was given. That last check is
    the important one, because the failure it catches is silent data loss.
    """
    current = (current or "").strip()
    addition = (addition or "").strip()
    if not addition:
        raise ValueError("nothing to add")

    prompt = (f"CURRENT RECORD:\n{current}\n\n"
              f"NEW INFORMATION THEY HAVE JUST GIVEN:\n{addition}")
    proposed = (await ask(SYSTEM, prompt)).strip()
    if proposed.startswith("```"):
        proposed = proposed.split("\n", 1)[-1].rsplit("```", 1)[0].strip()

    if not proposed:
        raise ValueError("the model returned an empty record")
    if "—" in proposed:
        raise ValueError("the proposed record contains an em dash")
    leaked = _META_NOTE.search(proposed)
    if leaked:
        raise ValueError(
            f"the proposed record annotates itself with {leaked.group(0)!r}, which is "
            "commentary about the fact rather than the fact")
    placeholder = _VERSION_PLACEHOLDER.search(proposed)
    if placeholder:
        raise ValueError(
            f"the proposed record contains the placeholder {placeholder.group(0)!r}, "
            "which would read as an unfinished sentence on a CV")
    # A correct edit adds; it does not shrink. Ten percent of slack allows for reflow and
    # tightened whitespace, and nothing more. Without this a truncated answer would
    # quietly propose deleting most of their career.
    if current and len(proposed) < len(current) * 0.9:
        raise ValueError(
            f"the proposed record is much shorter than the current one "
            f"({len(proposed)} characters against {len(current)}), so it was refused")
    return proposed


def _normalise(text: str) -> str:
    return " ".join(text.split())


_STOP = {"the", "a", "an", "and", "or", "of", "to", "in", "at", "on", "for", "with",
         "their", "he", "it", "its", "was", "were", "is", "are", "as", "by", "from",
         "also", "that", "this", "which", "up", "out"}


def _stem(word: str) -> str:
    """Crude and deliberately so: enough to see that "managed" and "managing" are the
    same claim, without pulling in a stemmer for one comparison."""
    for suffix in ("ing", "ed", "es", "s"):
        if len(word) > 4 and word.endswith(suffix):
            return word[: -len(suffix)]
    return word


def _content(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9+#]+", text.lower())
    return {_stem(w) for w in words if w not in _STOP and len(w) > 1}


def near_duplicates(before: str, added: list[str], threshold: float = 0.7) -> list[dict]:
    """Added lines that restate something the record already says.

    A proposal adding "Managed the 11 BI developers" to a record already saying "Led a
    team of 11 developers" loses nothing, so no other check sees it, and the record now
    says the same thing twice. Left alone it compounds: every later detail about that team
    adds another near-copy.

    Measured as how much of the ADDED line is already present, not as similarity between
    the two. A short restatement of one clause in a long existing line is exactly the case
    that matters, and a symmetric ratio scores it low because the lines differ in length.
    """
    existing = [(line, _content(line)) for line in (before or "").splitlines()
                if len(line.strip()) > 20]
    out = []
    for line in added:
        words = _content(line)
        if len(words) < 3:
            continue
        best, score = None, 0.0
        for other, other_words in existing:
            covered = len(words & other_words) / len(words)
            if covered > score:
                best, score = other, covered
        if score >= threshold:
            out.append({"added": line, "existing": best, "already_said": round(score, 2)})
    return out


def record_diff(before: str, after: str) -> dict:
    """What the proposal actually changes, as lines.

    Approving a change to the golden source should mean reading the change, not reading a
    fifteen thousand character file and trusting that only the right part moved.

    Removals are reported separately, because the prompt forbids them and one appearing
    means the proposal is doing something other than adding. They are filtered first: a
    line that grew past the wrap width shows up in a line diff as a removal plus two
    additions, and reporting that as lost content would cry wolf on every ordinary edit
    and teach them to ignore the one warning that matters. A removed line whose words all
    survive in what was added was reflowed, not deleted.
    """
    a = (before or "").splitlines()
    b = (after or "").splitlines()
    added, removed = [], []
    for line in difflib.ndiff(a, b):
        if line.startswith("+ ") and line[2:].strip():
            added.append(line[2:])
        elif line.startswith("- ") and line[2:].strip():
            removed.append(line[2:])
    haystack = _normalise(" ".join(added))
    # Trailing punctuation is stripped before the check: a sentence that gained a clause
    # loses its full stop to the middle of the new line, so "Delivered 50+ reports." is
    # not literally a substring of "Delivered 50+ reports and more besides."
    kept = [line for line in removed
            if _normalise(line).rstrip(" .,;:") not in haystack]
    return {"added": added, "removed": kept,
            "duplicates": near_duplicates(before, added)}
