"""Build the user's CV template from their career record.

The project ships one neutral, styled template (assets/base-template.docx) holding one
paragraph of each kind: name, headline, location, contact line, section title, summary,
skill line, role header, scope line, bullet, education row. This module clones those
paragraphs with the user's own details. The result is a complete, plain CV that the
generator (jobagent/cv/compose.py) then rewrites for each job, keeping its header, role
headers and education exactly as they are here.
"""
import re
import shutil
from pathlib import Path
from xml.sax.saxutils import escape

from jobagent.core.onboarding import Record
from jobagent.cv.docx_edit import DocxPackage, EditError

BASE = Path(__file__).parent / "assets" / "base-template.docx"

_P = re.compile(r"<w:p[ >].*?</w:p>", re.S)
_T = re.compile(r"<w:t(?: [^>]*)?>.*?</w:t>", re.S)


def _clone(template: str, *texts: str) -> str:
    slots = _T.findall(template)
    if len(slots) != len(texts):
        raise EditError(f"base template paragraph has {len(slots)} runs, got {len(texts)}")
    it = iter(texts)
    return _T.sub(lambda m: f'<w:t xml:space="preserve">{escape(next(it))}</w:t>', template)


def _no_dash(s: str) -> str:
    return re.sub(r"\s*—\s*", ", ", s or "").strip()


def build_template(rec: Record, dest: Path) -> Path:
    """Write the user's template to `dest` from a parsed career record."""
    if not rec.roles:
        raise EditError("the career record has no roles under '## Roles' to build a CV from")
    pkg = DocxPackage.load(BASE)
    xml = pkg.xml
    b0, b1 = xml.index("<w:body>") + len("<w:body>"), xml.index("</w:body>")
    body = xml[b0:b1]
    sect = body[body.rindex("<w:sectPr"):]
    (name, headline, loc, contact, sec, profile, _skills_title, skill, langs, _exp,
     head, scope, bullet, _edu_title, edu) = _P.findall(body)[:15]

    ident = rec.identity
    full = _no_dash(ident.get("name", "")) or "Your Name"
    first, _, last = full.upper().partition(" ")
    contact_bits = [ident.get(k, "") for k in ("email", "phone", "linkedin", "website")]
    contact_line = "  ·  ".join(_no_dash(b) for b in contact_bits if b)
    location = _no_dash(ident.get("location", ""))
    if ident.get("right to work"):
        location = f"{location}  ·  {_no_dash(ident['right to work'])}" if location else _no_dash(ident["right to work"])

    out = [_clone(name, first + (" " if last else ""), last),
           _clone(headline, _no_dash(ident.get("headline", "")) or "PROFESSIONAL"),
           _clone(loc, location or " "),
           _clone(contact, contact_line or " "),
           _clone(sec, "PROFESSIONAL SUMMARY"),
           _clone(profile, _no_dash(rec.summary) or " "),
           _clone(sec, "CORE SKILLS")]
    out += [_clone(skill, f"{_no_dash(l)}:  ", _no_dash(t)) for l, t in rec.skills[:6]]
    if rec.languages:
        out.append(_clone(langs, "Languages:  ", _no_dash(rec.languages)))
    out.append(_clone(sec, "PROFESSIONAL EXPERIENCE"))
    for r in rec.roles:
        where = ", ".join(x for x in (_no_dash(r.company), _no_dash(r.location)) if x)
        out.append(_clone(head, _no_dash(r.title), f"  ·  {where}" if where else "", _no_dash(r.dates)))
        out.append(_clone(bullet, "•  ", _no_dash(r.facts[0]) if r.facts else _no_dash(r.title)))
    if rec.education:
        out.append(_clone(sec, "EDUCATION"))
        for degree, inst, dates in rec.education:
            out.append(_clone(edu, _no_dash(degree), f"  ·  {_no_dash(inst)}" if inst else "",
                              _no_dash(dates)))
    else:
        out.append(_clone(sec, "EDUCATION"))
        out.append(_clone(edu, " ", "", ""))

    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(BASE, dest)
    pkg = DocxPackage.load(dest)
    pkg.xml = xml[:b0] + "".join(out) + sect + xml[b1:]
    pkg.save(dest)
    return dest
