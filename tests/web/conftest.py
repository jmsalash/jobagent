import pytest

from jobagent.web import app as app_module


@pytest.fixture(autouse=True)
def _passthrough_evidence_split(monkeypatch):
    """POST /challenge classifies the message with a model call before storing it.

    Almost every test in this package posts a challenge while caring about something
    else entirely (status transitions, the 409 path, master proposals), so give them a
    deterministic stand-in: the whole message becomes one career-scoped claim, which is
    what those tests already assume. Tests about the split itself patch
    `app_module.split_evidence` in their own body, overriding this.
    """
    async def _one_career_claim(text, ad_context=""):
        return [{"text": text, "scope": "career"}]

    monkeypatch.setattr(app_module, "split_evidence", _one_career_claim)
