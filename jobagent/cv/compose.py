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
    header: list[str]      # the paragraphs above the first section
    headline_index: int | None  # which of `header` is the headline; None: there is none
    sec: str
    profile: str
    skill: str
    bullet: str
    scope: str
    summary: list[str]
    skills: list[tuple[str, str]]
    languages_xml: str | None
    live_projects_xml: str | None
    roles: list[RoleSlot]
    education_xml: list[str]
    # Everything above the first section, verbatim (tables and shapes included).
    header_raw: str = ""
    # The sections in the file's own order: (kind, heading paragraph, verbatim body).
    # kind is summary, skills, experience, or fixed (copied as it is: education and any
    # section jobagent does not write, such as certifications).
    plan: list[tuple[str, str, str]] = field(default_factory=list)
    # What is typed before each bullet's text: "•  ", or "" when Word numbers the list.
    bullet_marker: str = "•  "

    @property
    def headline(self) -> str:
        return _plain(self.header[self.headline_index]) if self.headline_index is not None else ""


_BASE_INDEX = {"profile": 5, "skill": 7, "scope": 11, "bullet": 12}


def _base_paragraph(kind: str) -> str:
    """A paragraph style the user's template does not carry, from the shipped base."""
    from jobagent.cv.template import BASE
    xml = DocxPackage.load(BASE).xml
    body = xml[xml.index("<w:body>"):xml.index("</w:body>")]
    return _P.findall(body)[_BASE_INDEX[kind]]


# The headings a CV's sections go by, in English and Spanish. A heading is a paragraph
# whose whole text is one of these (any case, a trailing colon allowed).
HEADINGS = {
    "summary": ("professional summary", "summary", "profile", "professional profile",
                "personal profile", "about me", "about", "career summary", "executive summary",
                "overview", "personal statement", "objective", "career objective", "resumen",
                "resumen profesional", "perfil", "perfil profesional", "sobre mi", "sobre mí"),
    "skills": ("core skills", "skills", "key skills", "technical skills", "skills and tools",
               "competencies", "core competencies", "key competencies", "expertise",
               "areas of expertise", "technologies", "tech stack", "habilidades", "competencias",
               "conocimientos", "aptitudes", "skills and competencies"),
    "experience": ("professional experience", "experience", "work experience", "employment",
                   "employment history", "work history", "career history", "relevant experience",
                   "experiencia", "experiencia profesional", "experiencia laboral"),
    "education": ("education", "education and training", "academic background", "qualifications",
                  "education and qualifications", "academic qualifications", "formación",
                  "formacion", "formación académica", "educación", "estudios"),
}
_HEADING_KIND = {name: kind for kind, names in HEADINGS.items() for name in names}

_MONTH = (r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec|ene|abr|ago|dic)[a-zé]*\.?")
_DATE = rf"(?:{_MONTH}\s+(?:19|20)\d\d|\d{{1,2}}/(?:19|20)\d\d|(?:19|20)\d\d)"
_NOW = r"(?:present|current|now|today|ongoing|date|actualidad|presente|actual|hoy)"
DATE_RANGE = re.compile(rf"{_DATE}\s*(?:[-–—~]|to|until|a|hasta)\s*(?:{_DATE}|{_NOW})\b", re.I)
_GLYPH = re.compile(r"^\s*([•·▪▫●○◦‣⁃∙■□➢►▶✓✔\-–—*])[\s ]+")
_TAG = re.compile(r"<(/?)w:(p|tbl)(?=[\s>/])[^>]*?(/?)>")


def _top_blocks(body: str) -> list[tuple[int, int, str]]:
    """The body's top-level paragraphs and tables as (start, end, kind), counting nesting,
    so a paragraph inside a table or a text box is never taken for one of its own."""
    blocks, depth, start, kind = [], 0, 0, ""
    for m in _TAG.finditer(body):
        closing, name, selfclose = m.group(1), m.group(2), m.group(3)
        if closing:
            depth -= 1
            if depth == 0:
                blocks.append((start, m.end(), kind))
        elif selfclose:
            if depth == 0:
                blocks.append((m.start(), m.end(), name))
        else:
            if depth == 0:
                start, kind = m.start(), name
            depth += 1
    return blocks


def _tab_text(p: str) -> str:
    return _plain(p.replace("<w:tab/>", "<w:t>\t</w:t>"))


def _heading_kind(p: str) -> str | None:
    text = re.sub(r"\s+", " ", _plain(p)).strip().rstrip(":").strip().lower().replace("&", "and")
    return _HEADING_KIND.get(text)


def _signature(p: str) -> str:
    style = re.search(r'<w:pStyle w:val="([^"]*)"', p)
    rpr = re.search(r"<w:r\b[^>]*>\s*(<w:rPr>.*?</w:rPr>)?", p, re.S)
    return (style.group(1) if style else "") + "|" + ((rpr.group(1) or "") if rpr else "")


def _is_list(p: str) -> bool:
    ppr = re.search(r"<w:pPr>.*?</w:pPr>", p, re.S)
    return bool(ppr and ("<w:numPr>" in ppr.group(0) or re.search(r'w:pStyle w:val="[^"]*List', ppr.group(0))))


def _bullet_text(p: str) -> tuple[bool, str, str]:
    """(is a bullet, the marker typed before it, its text)."""
    t = _texts(p)
    if t and t[0].startswith("•") and len(t) >= 2:   # jobagent's own: "•  " in a run of its own
        return True, "•  ", "".join(t[1:]).strip()
    text = _plain(p)
    m = _GLYPH.match(text)
    if m:
        return True, text[:m.end()].lstrip(), text[m.end():].strip()
    if _is_list(p) and text.strip():
        return True, "", text.strip()
    return False, "", text


def _fill(p: str, *texts: str) -> str:
    """`p` with its text replaced by `texts`, one run each. When `p` has a different number
    of runs (Word splits runs wherever it likes), it is rebuilt: its paragraph properties,
    and each new run in the formatting of the run at that place (the last one after that)."""
    if len(_T.findall(p)) == len(texts):
        return _clone(p, *texts)
    head = re.match(r"<w:p\b[^>]*?/?>", p).group(0).replace("/>", ">")
    ppr = re.search(r"<w:pPr>.*?</w:pPr>", p, re.S)
    rprs = []
    for run in re.findall(r"<w:r\b[^>]*>(.*?)</w:r>", p, re.S):
        if "<w:t" in run:
            m = re.search(r"<w:rPr>.*?</w:rPr>", run, re.S)
            rprs.append(m.group(0) if m else "")
    rprs = rprs or [""]
    runs = "".join(f'<w:r>{rprs[min(i, len(rprs) - 1)]}<w:t xml:space="preserve">{xml_escape(t)}</w:t></w:r>'
                   for i, t in enumerate(texts))
    return head + (ppr.group(0) if ppr else "") + runs + "</w:p>"


def _role_label(block: list[str], dates: str) -> tuple[str, str]:
    """Title and employer from a role's header paragraphs, for prompts and labels only:
    the header itself is always copied as it is."""
    first = block[-1] if len(block) == 1 else None
    if first is not None and "<w:tab/>" in first and len(_texts(first)) >= 3:
        t = _texts(first)   # jobagent's own: title, "  ·  employer", tab, dates
        return t[0].strip(), t[1].strip().lstrip("·").strip()
    text = " | ".join(_tab_text(b) for b in block if _plain(b).strip())
    text = text.replace(dates, " ")
    parts = [s.strip(" ,|·") for s in re.split(r"\t|\||·| [-–—] | at ", text)]
    parts = [s for s in parts if s]
    return (parts[0] if parts else ""), " · ".join(parts[1:])


def _short(p: str, words: int = 10) -> bool:
    text = _plain(p).strip()
    return len(text.split()) <= words and not text.endswith(".")


def _parse_roles(paras: list[str], name: str):
    roles: list[RoleSlot] = []
    bullet_xml = scope_xml = None
    marker = "•  "
    pending: list[str] = []
    open_header = False
    for p in paras:
        text = _plain(p).strip()
        is_bullet, mark, btext = _bullet_text(p)
        if is_bullet and roles:
            role = roles[-1]
            real = [x for x in pending if _plain(x).strip()]
            if real and not role.bullets and role.scope is None:
                role.scope = " ".join(_plain(x).strip() for x in real)
                scope_xml = scope_xml or real[0]
            pending, open_header = [], False
            if bullet_xml is None:
                bullet_xml, marker = p, mark
            role.bullets.append(btext)
            continue
        m = DATE_RANGE.search(_tab_text(p)) if text else None
        if m:
            # The role's header: this line, and the short lines just above it (a title
            # line above an "employer, dates" line), with any spacing paragraphs.
            take, lines = [], 0
            for x in reversed(pending):
                if _plain(x).strip():
                    if lines == 2 or not _short(x, 20):
                        break
                    lines += 1
                take.insert(0, x)
            block = take + [p]
            title, company = _role_label([b for b in block if _plain(b).strip()], m.group(0))
            roles.append(RoleSlot("".join(block), title, company, m.group(0).strip(), None, []))
            pending, open_header = [], True
            continue
        if open_header and text and _short(p, 8) and "<w:i/>" not in p:
            roles[-1].header_xml += p           # "Employer, City" under a dated title line
            if not roles[-1].company:
                roles[-1].company = text
            continue
        open_header = False
        pending.append(p)
    if not roles:
        raise EditError(f"{name}: no roles with dates found under the experience heading; "
                        "each role needs its dates as a range, like Jan 2020 – Present or 2018 – 2021")
    return roles, bullet_xml, scope_xml, marker


def parse_template(path: Path) -> Template:
    xml = DocxPackage.load(path).xml
    b0, b1 = xml.index("<w:body>") + len("<w:body>"), xml.index("</w:body>")
    body = xml[b0:b1]
    blocks = _top_blocks(body)
    if not blocks:
        raise EditError(f"{path.name}: the document is empty")
    sect_pr = body[blocks[-1][1]:]
    sect_at = sect_pr.find("<w:sectPr")
    sect_pr = sect_pr[sect_at:] if sect_at >= 0 else ""

    def xml_of(b):
        return body[b[0]:b[1]]

    known = [(i, _heading_kind(xml_of(b))) for i, b in enumerate(blocks) if b[2] == "p"]
    known = [(i, k) for i, k in known if k]
    if not any(k == "experience" for _, k in known):
        tables = [b for b in blocks if b[2] == "tbl"]
        if tables and re.search("|".join(n for n in HEADINGS["experience"]), body, re.I):
            raise EditError(f"{path.name}: the experience section is inside a table; "
                            "CVs laid out in tables or columns can't be used yet")
        raise EditError(f"{path.name}: no experience heading (such as Experience, Work experience "
                        "or Professional experience) on a line of its own")
    # One section per kind: the first heading of each kind counts.
    seen, heads = set(), []
    for i, k in known:
        if k not in seen:
            seen.add(k)
            heads.append((i, k))
    first = heads[0][0]
    signatures = {_signature(xml_of(blocks[i])) for i, _ in heads}

    def other_heading(i):
        b = blocks[i]
        if b[2] != "p":
            return False
        p = xml_of(b)
        text = _plain(p).strip()
        return (text and len(text.split()) <= 6 and len(text) <= 40 and ":" not in text
                and not DATE_RANGE.search(text) and _signature(p) in signatures)

    starts = sorted([(i, k) for i, k in heads] +
                    [(i, "fixed") for i in range(first + 1, len(blocks))
                     if other_heading(i) and i not in {j for j, _ in heads}
                     and not (_heading_kind(xml_of(blocks[i])))])
    header_raw = body[:blocks[first][0]]
    header = [xml_of(b) for b in blocks[:first] if b[2] == "p"]

    plan, sections = [], {}
    for n, (i, kind) in enumerate(starts):
        end = starts[n + 1][0] if n + 1 < len(starts) else len(blocks)
        inner = blocks[i + 1:end]
        raw = body[blocks[i][1]:(blocks[end][0] if end < len(blocks) else blocks[-1][1])]
        if kind in ("summary", "skills", "experience") and any(b[2] == "tbl" for b in inner):
            if kind == "experience":
                raise EditError(f"{path.name}: the roles are laid out in a table; "
                                "CVs laid out in tables or columns can't be used yet")
            kind = "fixed"   # a summary or skills table is kept as it is
        if kind == "education":
            sections["education"] = [xml_of(b) for b in inner if b[2] == "p"]
            kind = "fixed"
        if kind != "fixed":
            sections[kind] = [xml_of(b) for b in inner]
        plan.append((kind, xml_of(blocks[i]), raw))

    sec_xml = xml_of(blocks[heads[0][0]])

    summary_paras = [p for p in sections.get("summary", []) if _plain(p).strip()]
    profile = summary_paras[0] if summary_paras else _base_paragraph("profile")

    skill_xml, languages_xml, live_xml, skills, plain_xml = None, None, None, [], None
    for p in sections.get("skills", []):
        t = _texts(p)
        text = _plain(p).strip()
        label = t[0].rstrip() if t else ""
        if "hyperlink" in p:
            live_xml = p
        elif label.lower().startswith(("languages", "idiomas")):
            languages_xml = p
        elif len(t) == 2 and label.endswith(":"):
            skill_xml = skill_xml or p
            skills.append((label.rstrip(":").strip(), t[1]))
        elif ":" in text[:40] and len(text.split(":", 1)[0].split()) <= 5 and text.split(":", 1)[1].strip():
            lab, rest = text.split(":", 1)
            skill_xml = skill_xml or p
            skills.append((lab.strip(), rest.strip()))
        elif text and plain_xml is None:
            plain_xml = p
    if skill_xml is None:
        skill_xml = plain_xml or _base_paragraph("skill")

    roles, bullet_xml, scope_xml, marker = _parse_roles(sections["experience"], path.name)
    if bullet_xml is None:
        bullet_xml, marker = _base_paragraph("bullet"), "•  "
    if scope_xml is None:
        scope_xml = _base_paragraph("scope")

    headline_index = None
    named = False
    for n, p in enumerate(header):
        text = _plain(p).strip()
        if not text:
            continue
        if not named:
            named = True
            continue
        letters = [ch for ch in text if ch.isalpha()]
        if (letters and sum(ch.isupper() for ch in letters) / len(letters) > 0.8
                and "@" not in text and not re.search(r"\d{3}", text)):
            headline_index = n
        break

    return Template(
        doc_head=xml[:b0], doc_tail=xml[b1:], sect_pr=sect_pr, header=header,
        headline_index=headline_index, sec=sec_xml, profile=profile,
        skill=skill_xml, bullet=bullet_xml, scope=scope_xml,
        summary=[_plain(p) for p in summary_paras], skills=skills,
        languages_xml=languages_xml, live_projects_xml=live_xml, roles=roles,
        education_xml=sections.get("education", []), header_raw=header_raw, plan=plan,
        bullet_marker=marker)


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
    head = t.header_raw
    if t.headline_index is not None and c.headline.strip():
        old = t.header[t.headline_index]
        head = head.replace(old, _fill(old, c.headline), 1)
    out = [head]
    for kind, heading, raw in t.plan:
        out.append(heading)
        if kind == "fixed":
            out.append(raw)
        elif kind == "summary":
            out += [_fill(t.profile, s) for s in c.summary if s.strip()]
        elif kind == "skills":
            out += [_fill(t.skill, f"{label}:  ", text) for label, text in c.skills]
            if c.live_projects and t.live_projects_xml:
                out.append(t.live_projects_xml)
            if t.languages_xml:
                out.append(t.languages_xml)
        elif kind == "experience":
            for slot, rc in zip(t.roles, c.roles):
                out.append(slot.header_xml)
                if rc.scope and t.scope:
                    out.append(_fill(t.scope, rc.scope))
                out += [_fill(t.bullet, t.bullet_marker, b.text) if t.bullet_marker
                        else _fill(t.bullet, b.text) for b in rc.bullets]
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
