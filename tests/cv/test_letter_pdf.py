import io

from fastapi.testclient import TestClient
from pypdf import PdfReader

from jobagent import db
from jobagent.core import career
from jobagent.cv.letter_pdf import letter_pdf
from jobagent.web.app import create_app

LETTER = ("Hi Acme team,\n\nI built the data platform at Northwind Retail, with dashboards for "
          "120 analysts across Lisbon and Porto. Señor Müller said it saved the team a week a "
          "month – and cost under €1,000.\n\nBest,\nAlex")


def _text(pdf: bytes) -> str:
    return "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)


def test_the_letter_pdf_is_readable_and_keeps_accents_and_dashes():
    pdf = letter_pdf(LETTER, title="Alex - Cover letter")
    assert pdf.startswith(b"%PDF-1.4") and pdf.rstrip().endswith(b"%%EOF")
    text = _text(pdf)
    for bit in ("Hi Acme team,", "Señor Müller", "–", "€1,000", "Best,"):
        assert bit in text


def test_a_long_letter_wraps_and_runs_onto_a_second_page():
    pdf = letter_pdf("\n\n".join(["A sentence that goes on for a while. " * 12] * 12))
    reader = PdfReader(io.BytesIO(pdf))
    assert len(reader.pages) == 2


def test_characters_outside_the_font_are_replaced_not_lost():
    assert "?" in _text(letter_pdf("Tokyo 東京"))


def _client(tmp_path, monkeypatch):
    rec = tmp_path / "career.md"
    rec.write_text("# Career record: Alex Example\n\n## Identity\n- Name: Alex Example\n")
    monkeypatch.setattr(career, "CAREER_PATH", rec)
    conn = db.connect(tmp_path / "t.db")
    job = db.create_job(conn, title="Lead Data Engineer", company="Acme", location="",
                        source="ondemand", apply_url="", description="")
    with_letter = db.create_application(conn, job, "ready")
    db.update_application(conn, with_letter, cover_letter=LETTER)
    without = db.create_application(conn, job, "scored")
    return TestClient(create_app(tmp_path / "t.db", tmp_path / "out")), with_letter, without


def test_the_letter_downloads_as_text_and_pdf_with_a_clear_name(tmp_path, monkeypatch):
    client, aid, _ = _client(tmp_path, monkeypatch)
    r = client.get(f"/api/packs/{aid}/letter.txt")
    assert r.status_code == 200 and r.text.startswith("Hi Acme team,")
    assert "Alex%20Example%20-%20Cover%20letter%20-%20Acme%20Lead%20Data%20Engineer.txt" in r.headers["content-disposition"]
    r = client.get(f"/api/packs/{aid}/letter.pdf")
    assert r.headers["content-type"] == "application/pdf" and "Señor" in _text(r.content)


def test_no_letter_yet_is_a_404_that_says_so(tmp_path, monkeypatch):
    client, _, without = _client(tmp_path, monkeypatch)
    r = client.get(f"/api/packs/{without}/letter.pdf")
    assert r.status_code == 404 and "no cover letter" in r.json()["detail"]
