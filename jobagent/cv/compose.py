"""Build a CV from structured content, using the master docx only as a style template.

Until 2026-11-11 every tailored CV was the two-page master with a handful of edits patched
into it. That made the master both the format and the source, and it broke down once the
master was full: any addition pushed the CV to three pages, all additions were dropped at
once, and the critics asked for the same missing things round after round. They put it
plainly: the source has to be ALL the experience (career.md), and each CV is written from
that, summarised for the job.

So the master now supplies:
- the paragraph styles (section title, profile paragraph, skill line, role header, scope
  line, bullet), cloned with new text;
- the parts that are never tailored and are copied verbatim: the name, headline slot,
  location and contact lines, every role header (title, employer, dates: vetted against
  their LinkedIn export), the Languages line, the Live projects line, and education;
- the page budget: a generated CV may be no longer than the master.

Everything else (headline text, summary, skills, scope lines, bullets) comes from
`CVContent`, which the generator writes from the career record.
"""
import math
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape
from xml.sax.saxutils import unescape as xml_unescape

from jobagent.cv.docx_edit import DocxPackage, EditError
from jobagent.cv.measure import USABLE_PT, _width

_T = re.compile(r"<w:t(?: [^>]*)?>(.*?)</w:t>", re.S)
_P = re.compile(r"<w:p[ >].*?</w:p>", re.S)

SECTION_TITLES = ("PROFESSIONAL SUMMARY", "CORE SKILLS", "PROFESSIONAL EXPERIENCE", "EDUCATION")


def _texts(p: str) -> list[str]:
    return [xml_unescape(t) for t in _T.findall(p)]


def _plain(p: str) -> str:
    return "".join(_texts(p))


def _clone(template: str, *texts: str) -> str:
    """The template paragraph with its text runs replaced, in order, by `texts`."""
    slots = _T.findall(template)
    if len(slots) != len(texts):
        raise EditError(f"template has {len(slots)} text runs, got {len(texts)} texts")
    it = iter(texts)
    return _T.sub(lambda m: f'<w:t xml:space="preserve">{xml_escape(next(it))}</w:t>', template)


@dataclass
class RoleSlot:
    """One role as the master lays it out. The header is never rewritten."""
    header_xml: str
    title: str
    company: str
    dates: str
    scope: str | None
    bullets: list[str]

    @property
    def label(self) -> str:
        return f"{self.title} · {self.company} · {self.dates}"


@dataclass
class Template:
    doc_head: str          # everything up to and including <w:body>
    doc_tail: str          # </w:body> and after
    sect_pr: str           # final section properties, kept as is
    header: list[str]      # name, headline, location, contact paragraphs
    headline_index: int    # which of `header` is the headline
    sec: str
    profile: str
    skill: str
    bullet: str
    scope: str | None
    summary: list[str]     # the master's own summary paragraphs (text), the fallback
    skills: list[tuple[str, str]]
    languages_xml: str | None
    live_projects_xml: str | None
    roles: list[RoleSlot]
    education_xml: list[str]

    @property
    def headline(self) -> str:
        return _plain(self.header[self.headline_index])


_BASE_INDEX = {"skill": 7, "scope": 11}


def _base_paragraph(kind: str) -> str:
    """A paragraph style the user's template does not carry, from the shipped base."""
    from jobagent.cv.template import BASE
    xml = DocxPackage.load(BASE).xml
    body = xml[xml.index("<w:body>"):xml.index("</w:body>")]
    return _P.findall(body)[_BASE_INDEX[kind]]


def parse_template(path: Path) -> Template:
    xml = DocxPackage.load(path).xml
    b0, b1 = xml.index("<w:body>") + len("<w:body>"), xml.index("</w:body>")
    body = xml[b0:b1]
    sect_at = body.rfind("<w:sectPr")
    sect_pr = body[sect_at:] if sect_at >= 0 else ""
    paras = _P.findall(body[:sect_at] if sect_at >= 0 else body)

    def is_sec(p):
        return _plain(p).strip() in SECTION_TITLES

    first_sec = next(i for i, p in enumerate(paras) if is_sec(p))
    header = paras[:first_sec]
    if len(header) < 2:
        raise EditError(f"{path.name}: expected a name and headline above the first section")

    sections: dict[str, list[str]] = {}
    current = None
    sec_xml = None
    for p in paras[first_sec:]:
        if is_sec(p):
            current = _plain(p).strip()
            sec_xml = sec_xml or p
            sections[current] = []
        elif current:
            sections[current].append(p)
    for need in SECTION_TITLES:
        if need not in sections:
            raise EditError(f"{path.name}: no {need} section")

    summary_paras = sections["PROFESSIONAL SUMMARY"]
    skills_paras = sections["CORE SKILLS"]
    skill_xml, languages_xml, live_xml, skills = None, None, None, []
    for p in skills_paras:
        t = _texts(p)
        label = t[0].rstrip() if t else ""
        if "hyperlink" in p:
            live_xml = p
        elif label.lower().startswith("languages"):
            languages_xml = p
        elif len(t) == 2 and label.endswith(":"):
            skill_xml = skill_xml or p
            skills.append((label.rstrip(":").strip(), t[1]))
    if skill_xml is None:
        skill_xml = _base_paragraph("skill")

    roles: list[RoleSlot] = []
    bullet_xml = scope_xml = None
    for p in sections["PROFESSIONAL EXPERIENCE"]:
        t = _texts(p)
        if "<w:tab/>" in p and len(t) >= 3:
            company = t[1].strip().lstrip("·").strip()
            roles.append(RoleSlot(p, t[0].strip(), company, t[-1].strip(), None, []))
        elif t and t[0].startswith("•"):
            bullet_xml = bullet_xml or p
            if roles:
                roles[-1].bullets.append("".join(t[1:]).strip())
        elif "<w:i/>" in p and roles:
            scope_xml = scope_xml or p
            roles[-1].scope = _plain(p).strip()
    if not roles or bullet_xml is None:
        raise EditError(f"{path.name}: no roles or bullets found")
    if scope_xml is None:
        scope_xml = _base_paragraph("scope")

    headline_index = 1
    return Template(
        doc_head=xml[:b0], doc_tail=xml[b1:], sect_pr=sect_pr, header=header,
        headline_index=headline_index, sec=sec_xml, profile=summary_paras[0],
        skill=skill_xml, bullet=bullet_xml, scope=scope_xml,
        summary=[_plain(p) for p in summary_paras], skills=skills,
        languages_xml=languages_xml, live_projects_xml=live_xml, roles=roles,
        education_xml=sections["EDUCATION"])


@dataclass
class Bullet:
    text: str
    source: str = ""
    priority: int = 2   # 1 must stay, 2 useful, 3 first to go when the page overflows


@dataclass
class RoleContent:
    scope: str | None = None
    bullets: list[Bullet] = field(default_factory=list)


@dataclass
class CVContent:
    headline: str
    summary: list[str]
    skills: list[tuple[str, str]]
    roles: list[RoleContent]
    live_projects: bool = False

    def to_dict(self) -> dict:
        return {
            "headline": self.headline, "summary": self.summary,
            "skills": [{"label": l, "text": t} for l, t in self.skills],
            "live_projects": self.live_projects,
            "roles": [{"scope": r.scope,
                       "bullets": [{"text": b.text, "source": b.source, "priority": b.priority}
                                   for b in r.bullets]} for r in self.roles],
        }


def content_from_dict(d: dict) -> CVContent:
    """The inverse of `CVContent.to_dict`: a saved draft back as content."""
    return CVContent(
        headline=d.get("headline", ""), summary=list(d.get("summary") or []),
        skills=[(s.get("label", ""), s.get("text", "")) for s in d.get("skills") or []],
        live_projects=bool(d.get("live_projects")),
        roles=[RoleContent(r.get("scope"), [Bullet(b.get("text", ""), b.get("source", ""), b.get("priority", 2))
                                            for b in r.get("bullets") or []]) for r in d.get("roles") or []])


def master_content(t: Template) -> CVContent:
    """The master's own words as content: the fallback for anything the generator gets
    wrong, and what a role falls back to when every proposed bullet is rejected."""
    return CVContent(
        headline=t.headline, summary=list(t.summary), skills=list(t.skills),
        live_projects=t.live_projects_xml is not None,
        roles=[RoleContent(r.scope, [Bullet(b, b, 1) for b in r.bullets]) for r in t.roles])


def render_xml(t: Template, c: CVContent) -> str:
    if len(c.roles) != len(t.roles):
        raise EditError(f"content has {len(c.roles)} roles, the template {len(t.roles)}")
    out = list(t.header)
    out[t.headline_index] = _clone(t.header[t.headline_index], c.headline)
    out.append(_clone(t.sec, "PROFESSIONAL SUMMARY"))
    out += [_clone(t.profile, s) for s in c.summary if s.strip()]
    out.append(_clone(t.sec, "CORE SKILLS"))
    out += [_clone(t.skill, f"{label}:  ", text) for label, text in c.skills]
    if c.live_projects and t.live_projects_xml:
        out.append(t.live_projects_xml)
    if t.languages_xml:
        out.append(t.languages_xml)
    out.append(_clone(t.sec, "PROFESSIONAL EXPERIENCE"))
    for slot, rc in zip(t.roles, c.roles):
        out.append(slot.header_xml)
        if rc.scope and t.scope:
            out.append(_clone(t.scope, rc.scope))
        out += [_clone(t.bullet, "•  ", b.text) for b in rc.bullets]
    out.append(_clone(t.sec, "EDUCATION"))
    out += t.education_xml
    return t.doc_head + "".join(out) + t.sect_pr + t.doc_tail


def write_cv(t: Template, c: CVContent, dest: Path) -> None:
    """Write `c` into `dest`, which must already be a copy of the template docx (so every
    other part of the package, styles and fonts and links, is the template's own)."""
    pkg = DocxPackage.load(dest)
    pkg.xml = render_xml(t, c)
    pkg.save(dest)


# Bullets are 10pt in every master; the "•  " prefix and the hanging indent take roughly
# 18pt of the line. Only used to estimate how many lines a drop will free, so close is
# good enough: the page count after re-rendering is what decides.
_BULLET_PT = 10.0
_BULLET_LINE_PT = USABLE_PT - 18


def _lines(text: str) -> int:
    return max(1, math.ceil(_width(text, _BULLET_PT) / _BULLET_LINE_PT))


def drop_candidates(c: CVContent) -> list[tuple[int, int]]:
    """(role, bullet) pairs in the order they should go when the page overflows: the
    generator's lowest priority first, then the oldest role first, then the last bullet
    of a role first. A role always keeps at least one bullet."""
    cands = []
    for ri, r in enumerate(c.roles):
        for bi, b in enumerate(r.bullets):
            if b.priority >= 2:
                cands.append((-b.priority, -ri, -bi, ri, bi))
    cands.sort()
    return [(ri, bi) for *_, ri, bi in cands]


MIN_SKILLS = 4


def trim(c: CVContent, lines_needed: int) -> list[str]:
    """Free roughly `lines_needed` lines. Page furniture goes before content: the Live
    projects line first, then priority-3 bullets, then skills lines beyond four, then
    priority-2 bullets. Returns what went. The first real run spent the page on a
    six-line skills block and a portfolio line, then dropped their partner-management and
    accelerator bullets to fit; this order is the fix."""
    dropped = []
    freed = 0
    if c.live_projects:
        c.live_projects = False
        freed += 2
        dropped.append("Live projects line")
    # Indices are recomputed after each pass: a pass compacts the bullet lists.
    p3 = [(ri, bi) for ri, bi in drop_candidates(c) if c.roles[ri].bullets[bi].priority >= 3]
    freed = _drop_bullets(c, p3, lines_needed, freed, dropped)
    while freed < lines_needed and len(c.skills) > MIN_SKILLS:
        label, text = c.skills.pop()
        freed += _lines(f"{label}:  {text}")
        dropped.append(f"skills line {label!r}")
    p2 = [(ri, bi) for ri, bi in drop_candidates(c) if c.roles[ri].bullets[bi].priority == 2]
    _drop_bullets(c, p2, lines_needed, freed, dropped)
    return dropped


def _drop_bullets(c: CVContent, order: list[tuple[int, int]], lines_needed: int,
                  freed: int, dropped: list[str]) -> int:
    for ri, bi in order:
        if freed >= lines_needed:
            break
        role = c.roles[ri]
        if bi >= len(role.bullets) or sum(x is not None for x in role.bullets) <= 1:
            continue
        b = role.bullets[bi]
        if b is None:
            continue
        role.bullets[bi] = None  # mark, compact after so indices stay valid
        freed += _lines(b.text)
        dropped.append(b.text)
    for r in c.roles:
        r.bullets = [b for b in r.bullets if b is not None]
    return freed


def _overflow_lines(pdf: Path, budget: int) -> int:
    from pypdf import PdfReader
    pages = PdfReader(str(pdf)).pages
    extra = pages[budget:]
    return sum(len([l for l in (p.extract_text() or "").splitlines() if l.strip()]) for p in extra)


def fit_to_budget(t: Template, c: CVContent, dest: Path, budget: int | None,
                  max_renders: int = 6) -> list[str]:
    """Write the CV, and if it runs past `budget` pages drop bullets (lowest priority,
    oldest role first) and re-render until it fits. Returns the dropped bullet texts.
    With no renderer available (budget None) it writes once and trusts the content."""
    from jobagent.cv.pdf import export_pdf
    write_cv(t, c, dest)
    if budget is None or shutil.which("soffice") is None:
        return []
    dropped: list[str] = []
    for _ in range(max_renders):
        with tempfile.TemporaryDirectory(prefix="jobagent-fit-") as work:
            probe = Path(work) / dest.name
            shutil.copy2(dest, probe)
            pdf = export_pdf(probe)
            if pdf is None:
                return dropped
            over = _overflow_lines(pdf, budget)
        if over <= 0:
            return dropped
        gone = trim(c, over + 1)
        if not gone:
            break
        dropped += gone
        write_cv(t, c, dest)
    return dropped
