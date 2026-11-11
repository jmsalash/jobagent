"""The finished CV and letter in the ad's language, from one master in any language."""
import json
import shutil

from jobagent.core import translate as tr
from jobagent.cv.docx_edit import DocxPackage
from tests.cv.composefix import make_template

EN_AD = ("We are looking for a data engineer to join our team. You will work with the "
         "business and build pipelines for the company. Experience in Python and SQL is "
         "required, and you will have the chance to grow with us in this role. ") * 2
ES_AD = ("Buscamos un consultor de IA para el equipo de Madrid. Tu experiencia en la "
         "implantación de soluciones de IA en el sector financiero será clave para el "
         "proyecto, y trabajarás con los clientes más importantes de la firma. ") * 2


def test_the_language_of_an_ad_is_told_without_a_model():
    assert tr.detect(EN_AD) == "en" and tr.detect(ES_AD) == "es" and tr.detect("Head of AI") == ""


def test_numbers_must_survive_the_translation():
    assert tr.missing_numbers("2.6M records, 11 developers, 2019", "2,6 M registros, 11 desarrolladores, 2019") == []
    assert tr.missing_numbers("50+ reports", "más de cincuenta informes") == ["number missing after translation: 50"]


async def test_a_cv_is_translated_run_by_run_and_keeps_its_formatting(tmp_path, monkeypatch):
    path = tmp_path / "cv.docx"
    make_template(path)
    before = DocxPackage.load(path)
    runs_before = len(before.text_chunks())

    async def fake(system, prompt, model=None):
        assert "Spanish" in system
        data = json.loads(prompt)
        return {"paragraphs": [{"p": p["p"], "runs": [r.upper() for r in p["runs"]]} for p in data["paragraphs"]]}
    monkeypatch.setattr(tr, "ask_json", fake)
    notes = await tr.translate_docx(path, "es")
    after = DocxPackage.load(path)
    assert notes == [] and len(after.text_chunks()) == runs_before
    import html
    assert html.unescape(after.extract_text()) == html.unescape(before.extract_text()).upper()


async def test_a_paragraph_that_comes_back_wrong_is_left_as_it_was(tmp_path, monkeypatch):
    path = tmp_path / "cv.docx"
    make_template(path)
    before = DocxPackage.load(path).extract_text()

    async def broken(system, prompt, model=None):
        return {"paragraphs": [{"p": p["p"], "runs": ["x"]} for p in json.loads(prompt)["paragraphs"]]}
    monkeypatch.setattr(tr, "ask_json", broken)
    notes = await tr.translate_docx(path, "es")
    assert DocxPackage.load(path).extract_text() == before or notes


def test_the_master_language_copies_are_found_again(tmp_path):
    cv = tmp_path / "Ana - CV - Acme.docx"
    cv.write_bytes(b"x")
    assert tr.originals(cv) == ("", None, None)
    tr.original_copy(cv, "en").write_bytes(b"x")
    lang, doc, letter = tr.originals(cv)
    assert lang == "en" and doc.name == "Ana - CV - Acme (English).docx" and letter.name == "letter (English).txt"


def test_bullets_go_lowest_priority_and_oldest_first_never_a_roles_last():
    content = {"roles": [
        {"bullets": [{"text": "new a", "priority": 1}, {"text": "new b", "priority": 3}]},
        {"bullets": [{"text": "old a", "priority": 2}, {"text": "old b", "priority": 3}, {"text": "old c", "priority": 2}]},
        {"bullets": [{"text": "only", "priority": 3}]}]}
    assert tr.drop_order(content) == ["old b", "new b", "old c"]
