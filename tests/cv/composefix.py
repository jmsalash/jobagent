"""A small docx shaped like his master CV, for the composer tests: name, headline,
location, contact, the four sections, two-run skill lines, a Languages line, role headers
with a tab before the dates, italic scope lines, "•  " bullets and education rows."""
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

DOC = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
       '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
       '<w:body>{body}<w:sectPr><w:pgSz w:w="11906"/></w:sectPr></w:body></w:document>')


def _r(text, extra=""):
    return f'<w:r><w:rPr>{extra}</w:rPr><w:t xml:space="preserve">{escape(text)}</w:t></w:r>'


def _p(*runs, extra=""):
    return f"<w:p>{extra}{''.join(runs)}</w:p>"


def head(title, company, dates):
    return _p(_r(title, "<w:b/>"), _r(f"  ·  {company}"), '<w:r><w:tab/></w:r>', _r(dates))


ROLES = [
    ("Founder", "Lingo Studio, Madrid", "2026 – Present", "Language app.", ["Built the app on GCP."]),
    ("Director of AI", "Contoso Labs, Tokyo", "May 2020 – Mar 2022", "Robotics spin-off.",
     ["Built the AI team from scratch.", "Chief researcher on national research."]),
    ("BI Consultant", "Fabrikam Bank & others, London", "Sep 2012 – Oct 2017", None,
     ["Led 11 developers."]),
]


def make_template(path: Path) -> Path:
    body = [
        _p(_r("ALEX "), _r("EXAMPLE")),
        _p(_r("AI LEADER  ·  HEAD OF AI")),
        _p(_r("Madrid, Spain")),
        _p(_r("+44 7000 000000  ·  me@example.com")),
        _p(_r("PROFESSIONAL SUMMARY", "<w:b/>")),
        _p(_r("Master summary with 20+ years.")),
        _p(_r("CORE SKILLS", "<w:b/>")),
        _p(_r("AI:  ", "<w:b/>"), _r("LLMs, PyTorch")),
        _p(_r("Data:  ", "<w:b/>"), _r("SQL, SAP")),
        _p(_r("Lead:  ", "<w:b/>"), _r("Hiring")),
        _p(_r("Languages:  ", "<w:b/>"), _r("Spanish, English")),
        _p(_r("PROFESSIONAL EXPERIENCE", "<w:b/>")),
    ]
    for title, company, dates, scope, bullets in ROLES:
        body.append(head(title, company, dates))
        if scope:
            body.append(_p(_r(scope, "<w:i/>")))
        body += [_p(_r("•  "), _r(b)) for b in bullets]
    body += [_p(_r("EDUCATION", "<w:b/>")), head("PhD, AI", "Example University", "2025 – present")]
    xml = DOC.format(body="".join(body))
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", xml)
    return path


RECORD = """# Career record
### Lingo Studio · Founder
- Built the app on Google Cloud (GCP) with serverless functions, 220+ graded texts.
### Contoso Labs · Director of AI
- Built the AI and robotics team from scratch: 4 engineers and researchers plus him.
- Managed robotics partners; integrated third-party manipulators into the platform.
### Fabrikam Bank
- Led 11 developers in London plus an offshore team of 8 in Poland.
"""
