"""Using the user's own Word file as their CV template, instead of the standard design.

Onboarding builds a template from the career record on jobagent's neutral base design
(jobagent/cv/template.py). Someone who already has a CV they like can use that file
instead: its fonts, colours, header and layout are then kept in every generated CV.

The file has to be laid out the way the generator reads a template (see
`jobagent.cv.compose.parse_template`), so it is checked before it replaces anything, and
a file that does not pass is refused with what to change. The template it replaces is
kept beside it as previous-template.docx.

A marker file records that the current template is the user's own, so saving a new
career record later rebuilds the standard design but never overwrites their file.
"""
import io
import shutil
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

from jobagent.cv import masters
from jobagent.cv.compose import SECTION_TITLES, parse_template
from jobagent.cv.docx_edit import EditError

MAX_BYTES = 10 * 1024 * 1024
PREVIOUS = "previous-template.docx"
OWN_MARKER = ".own-template"

LAYOUT = ("It needs your name and headline at the top; the headings PROFESSIONAL SUMMARY, "
          "CORE SKILLS, PROFESSIONAL EXPERIENCE and EDUCATION, each on a line of its own; "
          "each role on one line as title, employer, a tab, then the dates; and bullets "
          "that start with •.")


class TemplateError(ValueError):
    pass


@dataclass
class TemplateInfo:
    roles: int
    headline: str


def _explain(err: Exception) -> str:
    msg = str(err)
    missing = next((s for s in SECTION_TITLES if f"no {s} section" in msg), None)
    if missing:
        found = f"the {missing} heading"
    elif "headline" in msg:
        found = "your name and headline above the first heading"
    elif "roles or bullets" in msg:
        found = "any roles with bullets under PROFESSIONAL EXPERIENCE"
    else:
        found = "the section headings it reads a CV by"
    return f"This file can't be used as your CV template: jobagent couldn't find {found}. {LAYOUT}"


def check(data: bytes, filename: str = "") -> TemplateInfo:
    """Raise TemplateError, saying what to change, unless `data` is a usable template."""
    if len(data) > MAX_BYTES:
        raise TemplateError("The file is larger than 10 MB.")
    if filename and not filename.lower().endswith(".docx"):
        raise TemplateError("Your CV template has to be a Word (.docx) file. Open your CV in "
                            "Word and save it as .docx, or keep the standard design.")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            z.getinfo("word/document.xml")
    except (zipfile.BadZipFile, KeyError) as e:
        raise TemplateError("This doesn't look like a Word (.docx) file.") from e
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "template.docx"
        path.write_bytes(data)
        try:
            t = parse_template(path)
        except (EditError, StopIteration, ValueError) as e:
            raise TemplateError(_explain(e)) from e
    return TemplateInfo(roles=len(t.roles), headline=t.headline.strip())


def is_own() -> bool:
    return (masters._dir() / OWN_MARKER).exists() and masters.template_path().exists()


def install(data: bytes, filename: str = "") -> TemplateInfo:
    """Check `data`, then make it the template, keeping the one it replaces."""
    info = check(data, filename)
    dest = masters.template_path()
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        shutil.copy2(dest, dest.parent / PREVIOUS)
    dest.write_bytes(data)
    (dest.parent / OWN_MARKER).write_text(filename or dest.name, encoding="utf8")
    return info


def mark_standard() -> None:
    """The template is now jobagent's standard design, built from the career record."""
    (masters._dir() / OWN_MARKER).unlink(missing_ok=True)


def status() -> dict:
    d = masters._dir()
    path = masters.template_path()
    info = None
    if path.exists():
        try:
            t = parse_template(path)
            info = {"roles": len(t.roles), "headline": t.headline.strip()}
        except (EditError, StopIteration, ValueError):
            info = None
    own = is_own()
    marker = d / OWN_MARKER
    return {
        "exists": path.exists(),
        "own": own,
        "from_file": marker.read_text(encoding="utf8").strip() if own else None,
        "readable": info is not None,
        "roles": info["roles"] if info else 0,
        "previous": (d / PREVIOUS).exists(),
        "regional": sorted(p.name for p in d.glob(f"{masters.TEMPLATE}-*.docx")),
    }
