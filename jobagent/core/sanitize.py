import re

_SECRET_RE = re.compile(r"(?i)\b(app_id|app_key|api_key|key|token|shid)=[^&\s]+")


def sanitize(msg: str) -> str:
    """Redact query-string secrets (API keys/tokens) before an exception message is
    persisted (e.g. in runs.errors_json or applications.error) and exposed via the API."""
    return _SECRET_RE.sub(r"\1=***", msg)
