import zipfile
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape
import pytest

from jobagent.core import llm as llm_mod
from jobagent.cv import masters as masters_mod

DOC_TMPL = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
    "<w:body>{paras}</w:body></w:document>"
)


@pytest.fixture(autouse=True)
def _scratch_data_dir(tmp_path, monkeypatch):
    """Suite-wide safety net: every test gets its own empty data folder, so no test can
    read or write the user's real career record, database, CVs or rules."""
    from jobagent import config
    monkeypatch.setenv("JOBAGENT_DATA", str(tmp_path / "data"))
    monkeypatch.delenv("JOBAGENT_MASTERS_DIR", raising=False)
    config._reset_cache()
    monkeypatch.setattr(masters_mod, "MASTERS_DIR", tmp_path / "no-templates-in-tests")


@pytest.fixture(autouse=True)
def _no_real_llm_calls(request, monkeypatch):
    """Suite-wide safety net, the LLM twin of `_no_real_masters_dir`.

    Every test mocks the `ask`/`ask_json` binding in the module under test, which works
    until a code path grows a NEW model call the test never knew to mock. That call then
    reaches the real Agent SDK: the test does not fail, it HANGS for the SDK's own
    timeout, burns subscription quota, and on a heavier path could write real files.
    This happened for real when `split_evidence` was added to the challenge endpoint.

    `_query` is the single SDK touchpoint (jobagent/core/llm.py), so failing it here
    turns any unmocked call into an immediate, named error. A test that genuinely
    exercises `_query` patches it itself, which overrides this fixture for that test.
    """
    if request.node.get_closest_marker("live"):
        return  # the `live` marker means calling out for real is the whole point

    async def _refuse(system, prompt, model=None):
        raise AssertionError(
            "a test reached the real Claude Agent SDK. Mock ask/ask_json in the module "
            "under test, or patch jobagent.core.llm._query if the call is the point.")

    monkeypatch.setattr(llm_mod, "_query", _refuse)


@pytest.fixture
def make_docx(tmp_path: Path):
    def _make(name: str, paragraphs: list[str], sizes: list[int] | None = None) -> Path:
        # Fixture paragraphs are given as plain human text and escaped here, same as
        # real docx XML text nodes (e.g. "AI & DATA LEADER" -> "AI &amp; DATA LEADER").
        # `sizes`, when given, is one half-point <w:sz> value per paragraph (e.g. 20 for
        # the real masters' 10pt Core Skills runs), letting a test pin down the exact
        # font-size lookup master_edit.apply_proposal performs; omitted paragraphs (or
        # the whole list) get no <w:sz> at all, matching a real run relying on the
        # style default, same as the pre-existing bare-paragraph fixtures.
        sizes = sizes or []
        paras = []
        for i, p in enumerate(paragraphs):
            rpr = f"<w:rPr><w:sz w:val=\"{sizes[i]}\"/></w:rPr>" if i < len(sizes) else ""
            paras.append(
                f'<w:p><w:r>{rpr}<w:t xml:space="preserve">{xml_escape(p)}</w:t></w:r></w:p>'
            )
        path = tmp_path / name
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("word/document.xml", DOC_TMPL.format(paras="".join(paras)))
        return path

    return _make


@pytest.fixture(autouse=True)
def _no_real_browser(monkeypatch):
    """Suite-wide safety net: no test opens a real browser window. Tests that exercise
    the browser path switch it back on with their own fake."""
    from jobagent.core import browser
    monkeypatch.setattr(browser, "available", lambda: False)
