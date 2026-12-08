"""Templates made from ordinary Word CVs, not laid out the way jobagent's own are."""
import xml.dom.minidom
from pathlib import Path

import pytest

from jobagent.cv.compose import (Bullet, CVContent, RoleContent, master_content,
                                 parse_template, render_xml, write_cv)
from jobagent.cv.docx_edit import DocxPackage, EditError
from jobagent.cv.template import BASE

H1 = '<w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
LIST = '<w:pPr><w:pStyle w:val="ListParagraph"/><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr>'
BOLD = '<w:rPr><w:b/></w:rPr>'


def p(*runs, ppr=""):
    """A paragraph; each run is text, or (rPr, text)."""
    out = []
    for r in runs:
        rpr, text = r if isinstance(r, tuple) else ("", r)
        if text == "\t":
            out.append(f"<w:r>{rpr}<w:tab/></w:r>")
        else:
            out.append(f'<w:r>{rpr}<w:t xml:space="preserve">{text}</w:t></w:r>')
    return f"<w:p>{ppr}{''.join(out)}</w:p>"


def h(text):
    return p((BOLD, text), ppr=H1)


def li(*runs):
    return p(*runs, ppr=LIST)


def make(path: Path, *paras: str) -> Path:
    path.write_bytes(BASE.read_bytes())
    pkg = DocxPackage.load(path)
    xml = pkg.xml
    b0, b1 = xml.index("<w:body>") + len("<w:body>"), xml.index("</w:body>")
    body = xml[b0:b1]
    pkg.xml = xml[:b0] + "".join(paras) + body[body.rindex("<w:sectPr"):] + xml[b1:]
    pkg.save(path)
    return path


def word_cv(path):
    return make(
        path,
        p((BOLD, "Sam Rivera")),
        p("SENIOR DATA ENGINEER | ANALYTICS"),
        p("Lisbon, Portugal | sam@example.com | +351 000 000 000"),
        h("Profile"),
        p("Data engineer with ten years ", "of platform work."),
        h("Work Experience"),
        p((BOLD, "Data Engineer")),
        p("Acme Analytics, Lisbon | Jan 2020 – Present"),
        p("Platform team of six serving 40 analysts."),
        li("Built the ", "lakehouse."),
        li("Cut batch time by 80%."),
        p(""),
        p((BOLD, "Analyst"), "\t", "Example Bank", "\t", "2015 - 2019"),
        li("Wrote the risk reports."),
        h("Skills"),
        p((BOLD, "Data: "), "SQL, Spark"),
        p("Cloud: AWS"),
        h("Education"),
        p("MSc Computer Science, University of Somewhere, 2013 – 2015"),
        h("Certifications"),
        p("AWS Solutions Architect, 2022"),
    )


def test_an_ordinary_word_cv_is_read(tmp_path):
    t = parse_template(word_cv(tmp_path / "cv.docx"))
    assert t.headline == "SENIOR DATA ENGINEER | ANALYTICS"
    assert [(r.title, r.dates) for r in t.roles] == [("Data Engineer", "Jan 2020 – Present"),
                                                     ("Analyst", "2015 - 2019")]
    assert t.roles[0].company.startswith("Acme Analytics")
    assert t.roles[0].scope == "Platform team of six serving 40 analysts."
    assert t.roles[0].bullets == ["Built the lakehouse.", "Cut batch time by 80%."]
    assert t.roles[1].company == "Example Bank" and t.roles[1].bullets == ["Wrote the risk reports."]
    assert t.skills == [("Data", "SQL, Spark"), ("Cloud", "AWS")]
    assert t.summary == ["Data engineer with ten years of platform work."]


def test_its_own_content_renders_back_to_it_in_its_own_order_and_words(tmp_path):
    src = word_cv(tmp_path / "cv.docx")
    t = parse_template(src)
    out = tmp_path / "out.docx"
    out.write_bytes(src.read_bytes())
    write_cv(t, master_content(t), out)
    text = DocxPackage.load(out).extract_text()
    assert text.replace(" ", "") == DocxPackage.load(src).extract_text().replace(" ", "")
    assert text.index("Work Experience") < text.index("Skills") < text.index("Certifications")
    assert "PROFESSIONAL EXPERIENCE" not in text


def test_new_content_goes_into_its_styles_and_keeps_what_is_fixed(tmp_path):
    src = word_cv(tmp_path / "cv.docx")
    t = parse_template(src)
    c = CVContent(headline="HEAD OF DATA", summary=["New summary."], skills=[("ML", "PyTorch")],
                  roles=[RoleContent("New scope.", [Bullet("Shipped it.")]), RoleContent(None, [Bullet("Did it.")])])
    out = tmp_path / "out.docx"
    out.write_bytes(src.read_bytes())
    write_cv(t, c, out)
    text = DocxPackage.load(out).extract_text()
    for kept in ("Sam Rivera", "sam@example.com", "Acme Analytics, Lisbon | Jan 2020 – Present",
                 "Example Bank", "MSc Computer Science", "AWS Solutions Architect"):
        assert kept in text
    for new in ("HEAD OF DATA", "New summary.", "ML:", "PyTorch", "New scope.", "Shipped it.", "Did it."):
        assert new in text
    assert "Built the lakehouse" not in text and "SQL, Spark" not in text
    # A Word list numbers its own bullets: no "•" is typed in front of them.
    assert "•" not in text
    assert 'w:numId w:val="1"' in render_xml(t, c)


def test_the_render_is_well_formed_xml(tmp_path):
    t = parse_template(word_cv(tmp_path / "cv.docx"))
    xml.dom.minidom.parseString(render_xml(t, master_content(t)).encode())


def test_skills_and_summary_are_optional(tmp_path):
    src = make(tmp_path / "cv.docx", p("Sam Rivera"), p("sam@example.com"),
               h("EXPERIENCE"), p("Engineer, Acme, 2019 – 2024"), li("Built things."))
    t = parse_template(src)
    assert len(t.roles) == 1 and t.headline == ""
    c = CVContent(headline="X", summary=["S."], skills=[("A", "b")], roles=[RoleContent(None, [Bullet("Y.")])])
    rendered = render_xml(t, c)
    assert "Built things" not in rendered and "Y." in rendered and "S." not in rendered


@pytest.mark.parametrize("paras, says", [
    ((p("Sam"), h("Profile"), p("Text.")), "experience"),
    ((p("Sam"), h("Experience"), p("Engineer at Acme"), li("Built things.")), "dates"),
])
def test_what_cannot_be_read_is_refused_with_the_reason(tmp_path, paras, says):
    with pytest.raises(EditError, match=says):
        parse_template(make(tmp_path / "cv.docx", *paras))


def test_roles_laid_out_in_a_table_are_refused(tmp_path):
    table = ("<w:tbl><w:tr><w:tc>" + p("Engineer, Acme, 2019 – 2024") + "</w:tc><w:tc>"
             + li("Built things.") + "</w:tc></w:tr></w:tbl>")
    with pytest.raises(EditError, match="table"):
        parse_template(make(tmp_path / "cv.docx", p("Sam"), h("Experience"), table))


def test_a_long_title_line_above_the_dates_is_the_role_header(tmp_path):
    src = make(tmp_path / "cv.docx", p("Sam"), h("PROFESSIONAL EXPERIENCE"),
               p("Founder and Launch Director | Example Venture Ltd | Algarve, Portugal"),
               p("April 2024 - July 2026"),
               p("Identified a market opportunity and launched the business."),
               li("Took it from concept to trading in 22 months."))
    r = parse_template(src).roles[0]
    assert (r.title, r.dates) == ("Founder and Launch Director", "April 2024 - July 2026")
    assert r.company.startswith("Example Venture Ltd")
    assert r.scope == "Identified a market opportunity and launched the business."
