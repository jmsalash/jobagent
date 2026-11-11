import pytest

from jobagent.core import career
from jobagent.cv import masters
from jobagent.cv.docx_edit import EditError


@pytest.fixture
def named(monkeypatch, tmp_path):
    rec = tmp_path / "career.md"
    rec.write_text("# Career record: Alex Example\n\n## Identity\n- Name: Alex Example\n")
    monkeypatch.setattr(career, "CAREER_PATH", rec)


def test_the_template_folder_is_never_a_real_one_in_tests():
    assert not masters.MASTERS_DIR.exists()
    assert not masters.has_template()


def test_pick_region_rules():
    assert masters.pick_region("United Kingdom", "hybrid") == "UK"
    assert masters.pick_region("Germany", "hybrid") == "EU"
    assert masters.pick_region(None, "remote") == "EU"
    assert masters.pick_region("United States", "remote") == "UK"
    assert masters.pick_region("Spain", "onsite") == "EU"


def test_a_regional_template_wins_over_the_single_one(monkeypatch, tmp_path):
    monkeypatch.setattr(masters, "MASTERS_DIR", tmp_path)
    (tmp_path / "cv-template.docx").write_bytes(b"PK")
    assert masters.template_path("UK") == tmp_path / "cv-template.docx"
    (tmp_path / "cv-template-UK.docx").write_bytes(b"PK")
    assert masters.template_path("UK") == tmp_path / "cv-template-UK.docx"
    assert masters.template_path("EU") == tmp_path / "cv-template.docx"
    assert masters.master_path("anything", "UK") == tmp_path / "cv-template-UK.docx"
    assert masters.has_template()


def test_copying_without_a_template_says_to_finish_setup(monkeypatch, tmp_path):
    monkeypatch.setattr(masters, "MASTERS_DIR", tmp_path)
    with pytest.raises(EditError, match="finish setup"):
        masters.copy_master(None, "UK", "Acme", "Engineer", tmp_path / "out")


def test_copy_never_writes_into_the_template_folder(monkeypatch, tmp_path, make_docx):
    make_docx("cv-template.docx", ["x"])
    monkeypatch.setattr(masters, "MASTERS_DIR", tmp_path)
    with pytest.raises(EditError):
        masters.copy_master(None, "UK", "Acme", "Engineer", tmp_path)


def test_a_runaway_company_name_still_produces_a_usable_filename(tmp_path, monkeypatch, make_docx, named):
    make_docx("cv-template.docx", ["x"])
    monkeypatch.setattr(masters, "MASTERS_DIR", tmp_path)
    out = tmp_path.parent / "packs"
    out.mkdir(exist_ok=True)
    dest = masters.copy_master(
        None, "UK",
        "Example Recruiting (agency; client is an unnamed fast-growing technology company "
        "building the data, evaluation, and deployment layer for something ambitious)",
        "Head of Platform – Europe / United States | Platform / Data / Infrastructure", out)
    assert dest.exists()
    assert len(dest.name.encode("utf8")) <= 255
    assert dest.name.startswith("Alex Example - CV - Example Recruiting")


def test_a_multibyte_name_is_capped_in_bytes_not_characters(tmp_path, monkeypatch, make_docx):
    make_docx("cv-template.docx", ["x"])
    monkeypatch.setattr(masters, "MASTERS_DIR", tmp_path)
    out = tmp_path.parent / "packs"
    out.mkdir(exist_ok=True)
    dest = masters.copy_master(None, "UK", "株式会社サンプル" * 8, "エンジニア" * 10, out)
    assert dest.exists() and len(dest.name.encode("utf8")) <= 255


def test_a_short_name_is_left_exactly_as_it_is(tmp_path, monkeypatch, make_docx, named):
    make_docx("cv-template.docx", ["x"])
    monkeypatch.setattr(masters, "MASTERS_DIR", tmp_path)
    out = tmp_path.parent / "packs"
    out.mkdir(exist_ok=True)
    dest = masters.copy_master(None, "UK", "Acme", "Director of Engineering, London", out)
    assert dest.name == "Alex Example - CV - Acme Director of Engineering, London.docx"


def test_without_a_name_the_file_is_just_cv(tmp_path, monkeypatch, make_docx):
    make_docx("cv-template.docx", ["x"])
    monkeypatch.setattr(masters, "MASTERS_DIR", tmp_path)
    out = tmp_path.parent / "packs"
    out.mkdir(exist_ok=True)
    assert masters.copy_master(None, "EU", "Acme", "Engineer", out).name == "CV - Acme Engineer.docx"
