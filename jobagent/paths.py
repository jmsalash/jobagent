"""Where the user's own data lives.

Everything personal sits in one folder, `data/` at the repository root by default
(override with JOBAGENT_DATA). It is git-ignored, so the code can be shared without it:

    data/
      career.md            the career record: everything the user has done
      writing-rules.md     the user's own rules for generated text (not shown in the UI)
      jobagent.db          searches, jobs, applications
      output/              generated CVs and letters, one folder per application
      cv/                  the CV template(s): cv-template.docx, or -UK / -EU variants
"""
from pathlib import Path

from jobagent import config

ROOT = Path(__file__).resolve().parent.parent


def data_dir() -> Path:
    d = Path(config.get("JOBAGENT_DATA") or ROOT / "data").expanduser()
    d.mkdir(parents=True, exist_ok=True)
    return d


def career_path() -> Path:
    return data_dir() / "career.md"


def rules_path() -> Path:
    return data_dir() / "writing-rules.md"


def db_path() -> Path:
    return data_dir() / "jobagent.db"


def output_dir() -> Path:
    d = data_dir() / "output"
    d.mkdir(parents=True, exist_ok=True)
    return d


def cv_dir() -> Path:
    d = Path(config.get("JOBAGENT_MASTERS_DIR") or data_dir() / "cv").expanduser()
    d.mkdir(parents=True, exist_ok=True)
    return d
