import os
from pathlib import Path

ENV_PATH = Path(__file__).resolve().parent.parent / ".env"
_cache: dict[str, str] | None = None


def _reset_cache() -> None:
    global _cache
    _cache = None


def _load() -> dict[str, str]:
    global _cache
    if _cache is None:
        _cache = {}
        if ENV_PATH.exists():
            for line in ENV_PATH.read_text().splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                _cache[k.strip()] = v.strip().strip("'\"")
    return _cache


def get(key: str) -> str | None:
    return os.environ.get(key) or _load().get(key)
