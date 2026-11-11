"""The CV template and the generated CV's file name.

The template is a Word file in the data folder (data/cv). Generated CVs take their styles,
header, role headers and education from it; see jobagent/cv/compose.py. One template is
enough. Optional regional variants, cv-template-UK.docx and cv-template-EU.docx, are used
when present (for example to show a different phone number to UK employers).
"""
import re
import shutil
from pathlib import Path

from jobagent.core.career import candidate_name
from jobagent.cv.docx_edit import EditError
from jobagent.paths import cv_dir

# Set by tests; None means the data folder's cv directory.
MASTERS_DIR: Path | None = None

TEMPLATE = "cv-template"

UK_NAMES = {"united kingdom", "uk", "england", "scotland", "wales", "northern ireland", "great britain"}
EU_EEA = {
    "spain", "france", "germany", "italy", "portugal", "netherlands", "belgium", "ireland",
    "austria", "poland", "sweden", "denmark", "finland", "norway", "switzerland", "greece",
    "czech republic", "czechia", "romania", "hungary", "luxembourg", "estonia", "latvia",
    "lithuania", "slovakia", "slovenia", "croatia", "bulgaria", "cyprus", "malta", "iceland",
}


def _dir() -> Path:
    return MASTERS_DIR or cv_dir()


def pick_region(country: str | None, remote_policy: str) -> str:
    c = (country or "").strip().lower()
    if c in UK_NAMES:
        return "UK"
    if c in EU_EEA or not c:
        return "EU"
    return "UK" if remote_policy == "remote" else "EU"


def template_path(region: str | None = None) -> Path:
    """The regional template when there is one, otherwise the single template."""
    if region:
        regional = _dir() / f"{TEMPLATE}-{region}.docx"
        if regional.exists():
            return regional
    return _dir() / f"{TEMPLATE}.docx"


def has_template() -> bool:
    return any(_dir().glob(f"{TEMPLATE}*.docx"))


def master_path(role_family: str | None, region: str) -> Path:
    """Kept for callers that still pass a role family; it no longer chooses the file."""
    return template_path(region)


SUFFIX = ".docx"
# Filesystems cap a name at 255 bytes, and company and title come from the ad's own words
# (an agency once supplied a 219-character company field). Short enough for a file dialog.
MAX_NAME_CHARS = 90
MAX_NAME_BYTES = 180

_TRAILING = " -·,;:("


def _trim(text: str, limit: int = MAX_NAME_CHARS, byte_limit: int = MAX_NAME_BYTES) -> str:
    """Shorten a filename's variable part to fit, snapping to a word boundary when one is
    close enough. Never returns a name ending in a separator."""
    text = text.strip()
    if len(text) > limit:
        cut = text[:limit]
        space = cut.rfind(" ")
        text = (cut[:space] if space >= limit // 2 else cut).rstrip(_TRAILING)
    while text and len(text.encode("utf8")) > byte_limit:
        text = text[:-1].rstrip(_TRAILING)
    return text


def prefix() -> str:
    name = re.sub(r'[\\/:*?"<>|]', "", candidate_name()).strip()
    return f"{name} - CV - " if name else "CV - "


def copy_master(role_family: str | None, region: str, company: str, role_title: str,
                output_dir: Path) -> Path:
    """Copy the template into `output_dir` under the generated CV's name."""
    src = template_path(region)
    if not src.exists():
        raise EditError(f"no CV template found at {src}; finish setup first")
    safe = _trim(re.sub(r'[\\/:*?"<>|]', "", f"{company} {role_title}").strip())
    dest = Path(output_dir) / f"{prefix()}{safe}{SUFFIX}"
    if _dir().resolve() in dest.resolve().parents:
        raise EditError("refusing to write inside the template directory")
    shutil.copy2(src, dest)
    return dest
