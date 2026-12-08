"""Using the user's own Word file as their CV template, instead of the standard design.

Onboarding builds a template from the career record on jobagent's neutral base design
(jobagent/cv/template.py). Someone who already has a CV they like can use that file
instead: its fonts, colours, header and layout are then kept in every generated CV.

The file is read the way the generator reads any template (see
`jobagent.cv.compose.parse_template`): an experience heading and dated roles are all it
needs. It is checked before it replaces anything, and a file that does not pass is
refused with what to change. The template it replaces is
kept beside it as previous-template.docx.

A marker file records that the current template is the user's own, so saving a new
career record later rebuilds the standard design but never overwrites their file.
"""
import io
import shutil
import tempfile
import zipfile
from xml.dom import minidom
from xml.parsers.expat import ExpatError
from dataclasses import dataclass
from pathlib import Path

from jobagent.cv import masters
from jobagent.cv.compose import master_content, parse_template, render_xml
from jobagent.cv.docx_edit import EditError

MAX_BYTES = 10 * 1024 * 1024
PREVIOUS = "previous-template.docx"
OWN_MARKER = ".own-template"

LAYOUT = ("It needs a heading for your experience (such as Experience or Work experience) on "
          "a line of its own, and each role's dates written as a range, like Jan 2020 – Present "
          "or 2018 – 2021. Summary, skills and education headings are used when it has them. "
          "Layouts built from tables or columns can't be used yet.")


class TemplateError(ValueError):
    pass


@dataclass
class TemplateInfo:
    roles: int
    headline: str


def _explain(err: Exception) -> str:
    msg = str(err).split(": ", 1)[-1]
    return f"This file can't be used as your CV template: {msg}. {LAYOUT}"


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
            # Rebuilt from its own words, it must still be a valid document.
            minidom.parseString(render_xml(t, master_content(t)).encode("utf8"))
        except (EditError, StopIteration, ValueError) as e:
            raise TemplateError(_explain(e)) from e
        except ExpatError as e:
            raise TemplateError("This file's layout couldn't be rebuilt safely (it may use "
                                f"content controls or text boxes around its sections). {LAYOUT}") from e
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
