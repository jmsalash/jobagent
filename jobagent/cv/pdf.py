import logging
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from pypdf import PdfReader

from jobagent.cv.docx_edit import DocxPackage, EditError

logger = logging.getLogger(__name__)


def _word_coverage(source_text: str, target_text: str) -> float:
    words = {w.lower() for w in re.findall(r"[A-Za-z]{5,}", source_text)}
    if not words:
        return 1.0
    target = target_text.lower()
    return sum(1 for w in words if w in target) / len(words)


# A year alone on a line is a job heading that overflowed its right tab stop, so the date
# wrapped and left the year stranded. It is subtle enough to survive every check we had
# and obvious enough to notice while holding the page, which is the worst combination:
# six of their masters shipped it, on every CV generated from them, until they spotted it.
_ORPHANED_YEAR = re.compile(r"^\s*(?:19|20)\d\d\s*$")


def wrapped_date_lines(pdf_path: Path) -> list[str]:
    """Lines in the rendered PDF that are nothing but a year.

    Never raises. This reports a layout fault worth telling them about; it is not a gate,
    and a PDF it cannot parse is a problem for the checks that ARE gates to report.
    """
    try:
        text = "".join(page.extract_text() or "" for page in PdfReader(str(pdf_path)).pages)
    except Exception:  # noqa: BLE001 - an unreadable PDF is not this check's to report
        return []
    return [line.strip() for line in text.splitlines() if _ORPHANED_YEAR.match(line)]


def sanity_check(docx_path: Path, pdf_path: Path) -> bool:
    doc_text = DocxPackage.load(docx_path).extract_text()
    pdf_text = "".join(page.extract_text() or "" for page in PdfReader(str(pdf_path)).pages)
    return _word_coverage(doc_text, pdf_text) >= 0.9


def page_count(docx_path: Path) -> int | None:
    """How many pages this document renders to, or None when LibreOffice is absent.

    Used to hold a tailored CV to the length of the master it came from. Every master is
    two pages because they tuned them to be; content added from the career record can push
    that to three, and a three page CV is a worse document than one missing a keyword.
    """
    if shutil.which("soffice") is None:
        return None
    with tempfile.TemporaryDirectory(prefix="jobagent-pages-") as work:
        target = Path(work) / docx_path.name
        shutil.copy2(docx_path, target)
        try:
            pdf = export_pdf(target)
        except EditError:
            return None
        return len(PdfReader(str(pdf)).pages) if pdf else None


def export_pdf(docx_path: Path) -> Path | None:
    if shutil.which("soffice") is None:
        return None
    outdir = docx_path.parent
    # LibreOffice allows only one running instance per user profile directory.
    # Packs finishing at the same time launch concurrent conversions that
    # otherwise collide on the shared default profile, silently dropping some
    # PDFs. A unique profile dir per invocation lets them run side by side.
    with tempfile.TemporaryDirectory(prefix="jobagent-soffice-") as profile_dir:
        try:
            subprocess.run(
                ["soffice", f"-env:UserInstallation=file://{profile_dir}",
                 "--headless", "--convert-to", "pdf", "--outdir", str(outdir), str(docx_path)],
                check=True, capture_output=True, timeout=120,
            )
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
            raise EditError(f"soffice conversion failed for {docx_path.name}: {e}") from e
    pdf_path = outdir / (docx_path.stem + ".pdf")
    if not pdf_path.exists():
        raise EditError(f"soffice produced no PDF for {docx_path.name}")
    if not sanity_check(docx_path, pdf_path):
        raise EditError(f"PDF text coverage below 90% for {docx_path.name}")
    orphans = wrapped_date_lines(pdf_path)
    if orphans:
        # Not fatal: the pack is still worth having, and refusing it would leave them with
        # nothing over a layout fault they can see and fix. Logged so it is not silent.
        logger.warning("%s: a date wrapped, leaving %s alone on a line",
                       docx_path.name, ", ".join(orphans))
    return pdf_path
