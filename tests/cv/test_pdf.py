import subprocess
import pytest
from pathlib import Path
from jobagent.cv.pdf import export_pdf, _word_coverage, sanity_check
from jobagent.cv.docx_edit import EditError


def test_word_coverage_math():
    assert _word_coverage("alpha bravo charlie", "alpha bravo charlie delta") == 1.0
    assert _word_coverage("alpha bravo charlie", "alpha") == pytest.approx(1 / 3)
    assert _word_coverage("a b c", "") == 1.0  # no words of 5+ chars -> vacuously fine


def test_export_pdf_returns_none_without_soffice(monkeypatch, tmp_path):
    monkeypatch.setattr("jobagent.cv.pdf.shutil.which", lambda _: None)
    assert export_pdf(tmp_path / "x.docx") is None


def test_export_pdf_success(monkeypatch, tmp_path):
    """export_pdf returns the PDF path on success."""
    docx_path = tmp_path / "test.docx"
    pdf_path = tmp_path / "test.pdf"

    # Create a dummy docx file
    docx_path.touch()

    # Mock soffice as available
    monkeypatch.setattr("jobagent.cv.pdf.shutil.which", lambda _: "/usr/bin/soffice")

    # Mock subprocess to create the expected PDF
    def mock_run(*args, **kwargs):
        pdf_path.touch()

    monkeypatch.setattr("jobagent.cv.pdf.subprocess.run", mock_run)

    # Mock sanity_check to pass
    monkeypatch.setattr("jobagent.cv.pdf.sanity_check", lambda d, p: True)

    result = export_pdf(docx_path)
    assert result == pdf_path
    assert pdf_path.exists()


def test_export_pdf_raises_when_no_pdf_produced(monkeypatch, tmp_path):
    """export_pdf raises EditError when soffice doesn't produce a PDF."""
    docx_path = tmp_path / "test.docx"
    docx_path.touch()

    # Mock soffice as available
    monkeypatch.setattr("jobagent.cv.pdf.shutil.which", lambda _: "/usr/bin/soffice")

    # Mock subprocess to NOT create the PDF
    def mock_run(*args, **kwargs):
        pass

    monkeypatch.setattr("jobagent.cv.pdf.subprocess.run", mock_run)

    with pytest.raises(EditError, match="soffice produced no PDF"):
        export_pdf(docx_path)


def test_export_pdf_raises_when_sanity_check_fails(monkeypatch, tmp_path):
    """export_pdf raises EditError when text coverage sanity check fails."""
    docx_path = tmp_path / "test.docx"
    pdf_path = tmp_path / "test.pdf"

    # Create dummy files
    docx_path.touch()
    pdf_path.touch()

    # Mock soffice as available
    monkeypatch.setattr("jobagent.cv.pdf.shutil.which", lambda _: "/usr/bin/soffice")

    # Mock subprocess to create the PDF
    def mock_run(*args, **kwargs):
        pdf_path.touch()

    monkeypatch.setattr("jobagent.cv.pdf.subprocess.run", mock_run)

    # Mock sanity_check to fail
    monkeypatch.setattr("jobagent.cv.pdf.sanity_check", lambda d, p: False)

    with pytest.raises(EditError, match="PDF text coverage below 90%"):
        export_pdf(docx_path)


def test_export_pdf_raises_on_subprocess_error(monkeypatch, tmp_path):
    """export_pdf raises EditError when soffice conversion fails."""
    docx_path = tmp_path / "test.docx"
    docx_path.touch()

    # Mock soffice as available
    monkeypatch.setattr("jobagent.cv.pdf.shutil.which", lambda _: "/usr/bin/soffice")

    # Mock subprocess to raise CalledProcessError
    def mock_run(*args, **kwargs):
        raise subprocess.CalledProcessError(1, "soffice")

    monkeypatch.setattr("jobagent.cv.pdf.subprocess.run", mock_run)

    with pytest.raises(EditError, match="soffice conversion failed"):
        export_pdf(docx_path)


def test_export_pdf_uses_unique_user_installation_dir_per_call(monkeypatch, tmp_path):
    """LibreOffice allows only one instance per user profile directory, so two
    conversions running at once collide unless each gets its own
    UserInstallation dir. Concurrent packs finishing together reproduced this:
    three simultaneous conversions of the same file produced only two PDFs
    until each invocation passed a unique -env:UserInstallation dir."""
    docx_path = tmp_path / "test.docx"
    docx_path.touch()
    pdf_path = tmp_path / "test.pdf"

    monkeypatch.setattr("jobagent.cv.pdf.shutil.which", lambda _: "/usr/bin/soffice")
    monkeypatch.setattr("jobagent.cv.pdf.sanity_check", lambda d, p: True)

    seen_argvs = []

    def mock_run(argv, **kwargs):
        seen_argvs.append(argv)
        pdf_path.touch()

    monkeypatch.setattr("jobagent.cv.pdf.subprocess.run", mock_run)

    export_pdf(docx_path)
    pdf_path.unlink()
    export_pdf(docx_path)

    assert len(seen_argvs) == 2
    user_installs = []
    for argv in seen_argvs:
        assert argv[0] == "soffice"
        assert argv[1].startswith("-env:UserInstallation=file://")
        user_installs.append(argv[1])
    assert user_installs[0] != user_installs[1]


def test_export_pdf_raises_on_subprocess_timeout(monkeypatch, tmp_path):
    """export_pdf raises EditError when soffice times out."""
    docx_path = tmp_path / "test.docx"
    docx_path.touch()

    # Mock soffice as available
    monkeypatch.setattr("jobagent.cv.pdf.shutil.which", lambda _: "/usr/bin/soffice")

    # Mock subprocess to raise TimeoutExpired
    def mock_run(*args, **kwargs):
        raise subprocess.TimeoutExpired("soffice", 120)

    monkeypatch.setattr("jobagent.cv.pdf.subprocess.run", mock_run)

    with pytest.raises(EditError, match="soffice conversion failed"):
        export_pdf(docx_path)


def test_a_year_alone_on_a_line_is_reported(tmp_path, monkeypatch):
    # A year by itself means a job heading overflowed its tab stop and the date wrapped.
    import jobagent.cv.pdf as mod

    class FakePage:
        def __init__(self, text): self._t = text
        def extract_text(self): return self._t

    class FakeReader:
        def __init__(self, path): self.pages = [FakePage(
            "Director of AI & Robotics  ·  Contoso Labs Ltd., Tokyo   May 2020 – Mar\n2022\n"
            "Built the AI & robotics team from scratch\n")]

    monkeypatch.setattr(mod, "PdfReader", FakeReader)
    assert mod.wrapped_date_lines(tmp_path / "x.pdf") == ["2022"]


def test_a_clean_render_reports_nothing(tmp_path, monkeypatch):
    import jobagent.cv.pdf as mod

    class FakePage:
        def extract_text(self):
            return ("Director of AI & Robotics  ·  Contoso Labs Ltd., Tokyo  May 2020 – Mar 2022\n"
                    "MSc, AI and Robotics  ·  Example University  2017 – 2021\n")

    class FakeReader:
        def __init__(self, path): self.pages = [FakePage()]

    monkeypatch.setattr(mod, "PdfReader", FakeReader)
    assert mod.wrapped_date_lines(tmp_path / "x.pdf") == []
