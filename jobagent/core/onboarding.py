"""First run: turn the user's current CV into a career record and a CV template.

1. `extract_text` reads the uploaded file (PDF, DOCX or plain text).
2. `draft_career` asks the model to write the career record in a fixed structure, from the
   CV and whatever the user added in their own words. The user reviews and edits it.
3. `parse_record` reads the structure back (identity, roles, education, languages,
   skills), and `jobagent.cv.template.build_template` turns that into the CV template the
   generator writes into.
"""
import io
import re
import zipfile
from dataclasses import dataclass, field

from jobagent.core.llm import LONG_TIMEOUT, ask
from jobagent.cv.docx_edit import DocxPackage

MAX_UPLOAD_BYTES = 10 * 1024 * 1024


class UploadError(ValueError):
    pass


def extract_text(filename: str, data: bytes) -> str:
    if len(data) > MAX_UPLOAD_BYTES:
        raise UploadError("the file is larger than 10 MB")
    name = (filename or "").lower()
    if name.endswith(".pdf") or data[:4] == b"%PDF":
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data))
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    elif name.endswith(".docx") or data[:2] == b"PK":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                xml = z.read("word/document.xml").decode("utf8")
        except (zipfile.BadZipFile, KeyError) as e:
            raise UploadError("this does not look like a Word (.docx) file") from e
        text = DocxPackage([], xml, None).extract_text()
    else:
        text = data.decode("utf8", errors="replace")
    text = text.strip()
    if len(text) < 200:
        raise UploadError("could not read enough text from the file; try a PDF or DOCX, "
                          "or paste the text into the notes box")
    return text


FORMAT = """# Career record: <full name>

## Identity
- Name: <full name>
- Headline: <two or three job titles in CAPITALS joined by "  ·  ", only titles the roles evidence>
- Location: <city, country>
- Email: <email>
- Phone: <phone with country code>
- LinkedIn: <url or handle, if given>
- Website: <url, if given>
- Right to work: <only if stated>
- Open to: <work models and places, only if stated>

## Summary
<one short paragraph, 50 to 80 words, no "I">

## Roles
### <Job title> · <Employer>
- Location: <city, country>
- Dates: <Mon YYYY> – <Mon YYYY or Present>
- <one fact per line: what they did, for whom, with what, at what scale, with what result>

(one ### block per role, newest first; contracts and freelance work are roles too)

## Education
- <Degree, subject> · <Institution> · <YYYY> – <YYYY>

## Languages
<Language (level), Language (level)>

## Skills
- <Label>: <comma-separated list>
(four to six lines)

## Other
- <anything else worth knowing: certifications, awards, publications, side projects>"""

SYSTEM = f"""You turn a person's CV, plus anything they add in their own words, into their
career record: the single, complete source every future CV and cover letter will be
written from. Completeness matters more than polish: keep every fact, number, tool,
client, project and result the sources state, because a two-page CV will later choose
from it. Never invent anything: no dates, numbers, titles, employers or skills the
sources do not state. Leave out a field you have no information for rather than guess.
Never use the em dash character; use an en dash for date ranges.

Write it in exactly this Markdown structure, keeping the headings and the "- Key: value"
lines so the record can be read by code:

{FORMAT}

Return ONLY the Markdown."""


async def draft_career(cv_text: str, notes: str = "") -> str:
    prompt = f"THE CV:\n{cv_text}"
    if notes.strip():
        prompt += f"\n\nWHAT THEY ADDED IN THEIR OWN WORDS:\n{notes.strip()}"
    text = await ask(SYSTEM, prompt, timeout=LONG_TIMEOUT)
    text = re.sub(r"^```(?:markdown)?\s*|\s*```$", "", text.strip())
    return re.sub(r"\s*—\s*", ", ", text).strip()


@dataclass
class Role:
    title: str
    company: str
    location: str = ""
    dates: str = ""
    facts: list[str] = field(default_factory=list)


@dataclass
class Record:
    identity: dict = field(default_factory=dict)
    summary: str = ""
    roles: list[Role] = field(default_factory=list)
    education: list[tuple[str, str, str]] = field(default_factory=list)
    languages: str = ""
    skills: list[tuple[str, str]] = field(default_factory=list)


def _sections(md: str) -> dict[str, str]:
    out, current, buf = {}, None, []
    for line in md.splitlines():
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if m and not line.startswith("###"):
            if current:
                out[current] = "\n".join(buf).strip()
            current, buf = m.group(1).strip().lower(), []
        elif current:
            buf.append(line)
    if current:
        out[current] = "\n".join(buf).strip()
    return out


def _kv(line: str) -> tuple[str, str] | None:
    m = re.match(r"^\s*[-*]\s*([A-Za-z][A-Za-z ]{0,30}):\s*(.+?)\s*$", line)
    return (m.group(1).strip().lower(), m.group(2).strip()) if m else None


def parse_record(md: str) -> Record:
    """Read the structured parts of a career record. Lenient: missing parts are empty."""
    sec = _sections(md)
    rec = Record()
    for line in sec.get("identity", "").splitlines():
        kv = _kv(line)
        if kv:
            rec.identity[kv[0]] = kv[1]
    rec.summary = " ".join(sec.get("summary", "").split())

    role = None
    for line in sec.get("roles", "").splitlines():
        m = re.match(r"^###\s+(.+?)\s*$", line)
        if m:
            parts = [p.strip() for p in re.split(r"\s+·\s+", m.group(1))]
            role = Role(title=parts[0], company=parts[1] if len(parts) > 1 else "")
            rec.roles.append(role)
            continue
        if role is None:
            continue
        kv = _kv(line)
        if kv and kv[0] in ("location", "dates"):
            setattr(role, kv[0], kv[1])
        elif re.match(r"^\s*[-*]\s+", line):
            role.facts.append(re.sub(r"^\s*[-*]\s+", "", line).strip())

    for line in sec.get("education", "").splitlines():
        m = re.match(r"^\s*[-*]\s+(.+)$", line)
        if not m:
            continue
        parts = [p.strip().strip("*") for p in re.split(r"\s+·\s+", m.group(1))]
        degree = parts[0]
        dates = parts[-1] if len(parts) > 2 and re.search(r"\d{4}", parts[-1]) else ""
        inst = " · ".join(parts[1:-1] if dates else parts[1:])
        rec.education.append((degree, inst, dates))

    rec.languages = " ".join(sec.get("languages", "").split())
    for line in sec.get("skills", "").splitlines():
        kv = re.match(r"^\s*[-*]\s*([^:]{1,40}):\s*(.+)$", line)
        if kv:
            rec.skills.append((kv.group(1).strip(), kv.group(2).strip()))
    return rec
