import base64
import io
import time
import zipfile

import pytest
from fastapi.testclient import TestClient

from jobagent.core import career, onboarding, rules
from jobagent.core.onboarding import UploadError, extract_text, parse_record
from jobagent.cv import masters
from jobagent.cv.compose import master_content, parse_template
from jobagent.cv.docx_edit import DocxPackage
from jobagent.cv.template import BASE, build_template
from jobagent.web import app as app_module

RECORD = """# Career record: Alex Example

## Identity
- Name: Alex Example
- Headline: DATA ENGINEER  ·  ANALYTICS LEAD
- Location: Lisbon, Portugal
- Email: alex@example.com
- Phone: +351 000 000 000

## Summary
Data engineer with eight years building analytics platforms.

## Roles
### Data Engineer · Acme Analytics
- Location: Lisbon, Portugal
- Dates: Jan 2020 – Present
- Built the data platform used by 40 analysts.
- Cut nightly batch time from 6 hours to 40 minutes.

### Analyst · Example Bank
- Location: Porto, Portugal
- Dates: Sep 2015 – Dec 2019
- Wrote the monthly risk reports.

## Education
- MSc, Computer Science · University of Somewhere · 2013 – 2015

## Languages
Portuguese (native), English (fluent)

## Skills
- Data: SQL, Spark, dbt
- Cloud: AWS, Terraform
"""

CV_TEXT = "Alex Example, data engineer. " * 20


def test_a_record_is_read_back_into_its_parts():
    rec = parse_record(RECORD)
    assert rec.identity["name"] == "Alex Example"
    assert [(r.title, r.company, r.dates) for r in rec.roles] == [
        ("Data Engineer", "Acme Analytics", "Jan 2020 – Present"),
        ("Analyst", "Example Bank", "Sep 2015 – Dec 2019")]
    assert rec.roles[0].facts[0] == "Built the data platform used by 40 analysts."
    assert rec.education == [("MSc, Computer Science", "University of Somewhere", "2013 – 2015")]
    assert rec.skills == [("Data", "SQL, Spark, dbt"), ("Cloud", "AWS, Terraform")]
    assert rec.languages.startswith("Portuguese")


def test_the_template_built_from_a_record_is_one_the_generator_can_use(tmp_path):
    dest = build_template(parse_record(RECORD), tmp_path / "cv-template.docx")
    t = parse_template(dest)
    assert [r.company for r in t.roles] == ["Acme Analytics, Lisbon, Portugal",
                                           "Example Bank, Porto, Portugal"]
    assert t.headline == "DATA ENGINEER  ·  ANALYTICS LEAD"
    assert t.scope is not None                      # borrowed from the base template
    text = DocxPackage.load(dest).extract_text()
    assert "ALEX EXAMPLE" in text and "alex@example.com" in text
    assert "MSc, Computer Science" in text and "Languages:  Portuguese" in text
    assert master_content(t).roles[0].bullets[0].text.startswith("Built the data platform")


def test_the_shipped_base_template_carries_no_personal_details():
    with zipfile.ZipFile(BASE) as z:
        names = z.namelist()
        assert not any("thumbnail" in n for n in names)
        rels = z.read("word/_rels/document.xml.rels").decode()
        assert "External" not in rels
        assert "FIRST" in z.read("word/document.xml").decode()


def test_plain_text_and_docx_uploads_are_read():
    assert extract_text("cv.txt", CV_TEXT.encode()).startswith("Alex Example")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml",
                   '<w:document xmlns:w="w"><w:body><w:p><w:r><w:t>'
                   + CV_TEXT + "</w:t></w:r></w:p></w:body></w:document>")
    assert "data engineer" in extract_text("cv.docx", buf.getvalue())


def test_an_unreadable_upload_says_what_to_do():
    with pytest.raises(UploadError, match="notes box"):
        extract_text("cv.txt", b"too short")


def test_the_never_write_list_is_enforced(tmp_path, monkeypatch):
    rules.ensure_rules_file()
    p = rules.rules_path()
    p.write_text(p.read_text() + "- Rockstar Engineer\n")
    assert rules.never_write() == ["Rockstar Engineer"]
    assert rules.banned_on_page().search("A rockstar engineer at heart")
    assert not rules.banned_on_page().search("An engineer")
    assert "Rockstar Engineer" in rules.rules_block()


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(career, "CAREER_PATH", tmp_path / "career.md")
    monkeypatch.setattr(masters, "MASTERS_DIR", tmp_path / "cv")
    (tmp_path / "cv").mkdir()

    async def fake_draft(cv_text, notes=""):
        return RECORD

    monkeypatch.setattr(onboarding, "draft_career", fake_draft)
    return TestClient(app_module.create_app(tmp_path / "t.db", tmp_path / "out"))


def _wait_ready(client):
    for _ in range(50):
        st = client.get("/api/onboarding").json()
        if st["state"] != "working":
            return st
        time.sleep(0.05)
    raise AssertionError("onboarding never finished")


def test_first_run_goes_from_upload_to_a_saved_record_and_template(client):
    assert client.get("/api/setup").json()["career"] is False
    r = client.post("/api/onboarding/cv", json={
        "filename": "cv.txt", "content_base64": base64.b64encode(CV_TEXT.encode()).decode(),
        "notes": "I also mentored two juniors."})
    assert r.status_code == 202
    st = _wait_ready(client)
    assert st["state"] == "ready" and "Acme Analytics" in st["draft"]

    assert client.post("/api/onboarding/accept", json={"text": st["draft"]}).status_code == 204
    setup = client.get("/api/setup").json()
    assert setup["career"] and setup["template"] and setup["name"] == "Alex Example"
    assert client.get("/api/onboarding").json()["state"] == "idle"
    assert rules.rules_path().exists()


def test_a_record_without_roles_is_not_accepted(client):
    r = client.post("/api/onboarding/accept", json={"text": "# Career record\n\nNothing yet."})
    assert r.status_code == 400 and "Roles" in r.json()["detail"]


def test_an_empty_upload_is_refused_with_directions(client):
    r = client.post("/api/onboarding/cv", json={"filename": "", "content_base64": "", "notes": ""})
    assert r.status_code == 400 and "notes box" in r.json()["detail"]


# Their own Word file as the CV template.

def _template_bytes(tmp_path, swap=None):
    path = build_template(parse_record(RECORD), tmp_path / "mine.docx")
    if swap:
        pkg = DocxPackage.load(path)
        pkg.xml = pkg.xml.replace(*swap)
        pkg.save(path)
    return path.read_bytes()


def _b64(data):
    return base64.b64encode(data).decode()


def test_their_own_template_is_checked_installed_and_survives_a_new_record(client, tmp_path):
    mine = _template_bytes(tmp_path, swap=("Acme Analytics", "Mine Corp"))
    r = client.post("/api/cv-template", json={"filename": "My CV.docx", "content_base64": _b64(mine)})
    assert r.status_code == 200
    st = r.json()
    assert st["own"] and st["readable"] and st["roles"] == 2 and st["from_file"] == "My CV.docx"
    assert masters.template_path().read_bytes() == mine

    client.post("/api/onboarding/cv", json={"filename": "cv.txt", "content_base64": _b64(CV_TEXT.encode())})
    assert client.post("/api/onboarding/accept", json={"text": _wait_ready(client)["draft"]}).status_code == 204
    assert masters.template_path().read_bytes() == mine

    r = client.get("/api/cv-template/file")
    assert r.status_code == 200 and r.content == mine


def test_a_file_without_the_layout_is_refused_and_nothing_changes(client, tmp_path):
    before = _template_bytes(tmp_path)
    masters.template_path().write_bytes(before)
    bad = _template_bytes(tmp_path, swap=("CORE SKILLS", "WHAT I KNOW"))
    r = client.post("/api/cv-template", json={"filename": "cv.docx", "content_base64": _b64(bad)})
    assert r.status_code == 400
    assert "CORE SKILLS heading" in r.json()["detail"] and "PROFESSIONAL EXPERIENCE" in r.json()["detail"]
    assert masters.template_path().read_bytes() == before
    assert client.get("/api/cv-template").json()["own"] is False


def test_only_word_files_are_taken(client):
    r = client.post("/api/cv-template", json={"filename": "cv.pdf", "content_base64": _b64(b"%PDF-1.4 ...")})
    assert r.status_code == 400 and ".docx" in r.json()["detail"]
    r = client.post("/api/cv-template", json={"filename": "cv.docx", "content_base64": _b64(b"not a zip")})
    assert r.status_code == 400 and "Word" in r.json()["detail"]


def test_going_back_to_the_standard_design_keeps_their_file_as_previous(client, tmp_path):
    assert client.post("/api/cv-template/standard").status_code == 400  # no record yet
    mine = _template_bytes(tmp_path, swap=("Acme Analytics", "Mine Corp"))
    client.post("/api/cv-template", json={"filename": "mine.docx", "content_base64": _b64(mine)})
    career.save_career(RECORD)
    r = client.post("/api/cv-template/standard")
    assert r.status_code == 200 and r.json()["own"] is False and r.json()["previous"]
    assert (masters.MASTERS_DIR / "previous-template.docx").read_bytes() == mine
    assert b"Mine Corp" not in masters.template_path().read_bytes()
