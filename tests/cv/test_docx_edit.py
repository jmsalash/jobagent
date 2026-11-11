import pytest
from jobagent.cv.docx_edit import DocxPackage, EditError


def test_replace_once_and_save_roundtrip(make_docx, tmp_path):
    src = make_docx("a.docx", ["Hello world", "Second para"])
    pkg = DocxPackage.load(src)
    pkg.replace_once("Hello world", "Hola mundo")
    out = tmp_path / "out.docx"
    pkg.save(out)
    assert "Hola mundo" in DocxPackage.load(out).extract_text()


def test_replace_once_rejects_zero_and_multiple(make_docx):
    src = make_docx("b.docx", ["dup", "dup"])
    pkg = DocxPackage.load(src)
    with pytest.raises(EditError):
        pkg.replace_once("missing", "x")
    with pytest.raises(EditError):
        pkg.replace_once("dup", "x")


def test_save_blocks_em_dash(make_docx, tmp_path):
    src = make_docx("c.docx", ["clean"])
    pkg = DocxPackage.load(src)
    pkg.replace_once("clean", "bad — text")
    with pytest.raises(EditError):
        pkg.save(tmp_path / "out.docx")


def test_save_blocks_malformed_xml(make_docx, tmp_path):
    src = make_docx("f.docx", ["clean"])
    pkg = DocxPackage.load(src)
    # forcibly break well-formedness, e.g. as an unescaped "&" would
    pkg.xml = pkg.xml.replace("clean", "bad & broken")
    with pytest.raises(EditError, match="not well-formed"):
        pkg.save(tmp_path / "out.docx")


def test_move_paragraph_before(make_docx, tmp_path):
    src = make_docx("d.docx", ["AAA first", "BBB second", "CCC third"])
    pkg = DocxPackage.load(src)
    pkg.move_paragraph_before("CCC third", "AAA first")
    text = pkg.extract_text()
    assert text.index("CCC") < text.index("AAA") < text.index("BBB")


def test_text_chunks(make_docx):
    src = make_docx("e.docx", ["one", "two"])
    assert DocxPackage.load(src).text_chunks() == ["one", "two"]
