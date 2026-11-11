from pathlib import Path

import pytest

from jobagent.cv import compose as mod
from jobagent.cv.compose import (Bullet, CVContent, RoleContent, drop_candidates,
                                 fit_to_budget, master_content, parse_template, render_xml,
                                 trim, write_cv)
from jobagent.cv.docx_edit import DocxPackage
from tests.cv.composefix import make_template


@pytest.fixture
def tmpl(tmp_path):
    return make_template(tmp_path / "Master - UK.docx")


def _copy(src: Path, dest: Path) -> Path:
    dest.write_bytes(src.read_bytes())
    return dest


def test_the_template_is_read_by_shape(tmpl):
    t = parse_template(tmpl)
    assert t.headline == "AI LEADER  ·  HEAD OF AI"
    assert [r.company for r in t.roles] == ["Lingo Studio, Madrid", "Contoso Labs, Tokyo",
                                           "Fabrikam Bank & others, London"]
    assert t.roles[1].bullets == ["Built the AI team from scratch.", "Chief researcher on national research."]
    assert t.roles[2].scope is None
    assert [s[0] for s in t.skills] == ["AI", "Data", "Lead"]
    assert t.languages_xml and len(t.education_xml) == 1


def test_the_masters_own_content_renders_back_to_the_master(tmpl, tmp_path):
    t = parse_template(tmpl)
    out = _copy(tmpl, tmp_path / "out.docx")
    write_cv(t, master_content(t), out)
    assert DocxPackage.load(out).extract_text() == DocxPackage.load(tmpl).extract_text()


def test_new_content_keeps_headers_contact_languages_and_education_verbatim(tmpl, tmp_path):
    t = parse_template(tmpl)
    c = CVContent(
        headline="FRONTIER AI  ·  HEAD OF AI", summary=["New summary."],
        skills=[("Physical AI", "ROS, robot learning")],
        roles=[RoleContent("Solo product.", [Bullet("Shipped it.")]),
               RoleContent(None, [Bullet("Managed robotics partners.")]),
               RoleContent(None, [Bullet("Led 11 developers in London.")])])
    out = _copy(tmpl, tmp_path / "out.docx")
    write_cv(t, c, out)
    text = DocxPackage.load(out).extract_text()
    for fixed in ("ALEX EXAMPLE", "+44 7000 000000", "Languages:  Spanish, English",
                  "Founder  ·  Lingo Studio, Madrid2026 – Present", "PhD, AI  ·  Example University2025 – present"):
        assert fixed in text
    assert "FRONTIER AI  ·  HEAD OF AI" in text and "Physical AI:  ROS, robot learning" in text
    assert "Master summary" not in text and "Built the AI team" not in text


def test_the_role_count_cannot_change(tmpl):
    t = parse_template(tmpl)
    c = master_content(t)
    c.roles.pop()
    with pytest.raises(Exception):
        render_xml(t, c)


def _content():
    return CVContent("H  ·  I", ["s"], [("a", "b")], roles=[
        RoleContent(None, [Bullet("new 1", priority=1), Bullet("new 3", priority=3)]),
        RoleContent(None, [Bullet("mid 2", priority=2), Bullet("mid 3", priority=3)]),
        RoleContent(None, [Bullet("old 3", priority=3)]),
    ])


def test_trimming_drops_low_priority_from_the_oldest_role_first_and_never_empties_a_role():
    c = _content()
    assert drop_candidates(c)[:2] == [(2, 0), (1, 1)]
    gone = trim(c, 2)
    assert gone == ["mid 3", "new 3"]          # "old 3" is its role's only bullet
    assert [len(r.bullets) for r in c.roles] == [1, 1, 1]
    assert c.roles[0].bullets[0].text == "new 1"


def test_fitting_re_renders_until_the_cv_is_within_budget(tmpl, tmp_path, monkeypatch):
    t = parse_template(tmpl)
    c = _content()
    out = _copy(tmpl, tmp_path / "out.docx")
    overflow = iter([3, 0])
    monkeypatch.setattr(mod.shutil, "which", lambda name: "/usr/bin/soffice")
    import jobagent.cv.pdf as pdf_mod
    monkeypatch.setattr(pdf_mod, "export_pdf", lambda p: p)
    monkeypatch.setattr(mod, "_overflow_lines", lambda pdf, budget: next(overflow))
    dropped = fit_to_budget(t, c, out, budget=2)
    assert dropped and all(len(r.bullets) >= 1 for r in c.roles)
    assert "mid 3" not in DocxPackage.load(out).extract_text()


def test_without_a_renderer_the_cv_is_written_once(tmpl, tmp_path, monkeypatch):
    t = parse_template(tmpl)
    out = _copy(tmpl, tmp_path / "out.docx")
    monkeypatch.setattr(mod.shutil, "which", lambda name: None)
    assert fit_to_budget(t, _content(), out, budget=2) == []
    assert "new 3" in DocxPackage.load(out).extract_text()


def test_page_furniture_goes_before_useful_bullets():
    c = _content()
    c.live_projects = True
    c.skills = [("a", "b"), ("c", "d"), ("e", "f"), ("g", "h"), ("i", "j")]
    c.roles[1].bullets[1].priority = 2          # no priority-3 bullet left to give up but "new 3"
    gone = trim(c, 4)
    assert gone[0] == "Live projects line"
    assert "skills line 'i'" in gone
    assert len(c.skills) == 4
    assert "mid 2" not in gone or gone.index("mid 2") > gone.index("skills line 'i'")
