import pytest
from pathlib import Path
from jobagent.cv.measure import TTF, ARIAL, USABLE_PT, fits_one_row

needs_font = pytest.mark.skipif(not Path(ARIAL).exists(), reason="Arial not present")


def test_usable_width_constant():
    assert abs(USABLE_PT - 498.9) < 0.1


@needs_font
def test_short_string_fits_long_string_wraps():
    assert fits_one_row("AI & DATA LEADER", 11)
    assert not fits_one_row("x" * 400, 11)


@needs_font
def test_width_monotonic():
    f = TTF(ARIAL)
    assert f.width("abc", 10) < f.width("abcdef", 10)


def test_bold_is_measured_with_the_bold_face():
    # Bold Arial is wider than regular. Measuring a bold line with the regular face
    # under-reports it, and the lines this module protects (the headline, every job
    # heading) are bold.
    from jobagent.cv.measure import _width, ARIAL, ARIAL_BOLD
    text = "Director of AI & Robotics / Chief Researcher"
    assert _width(text, 11, ARIAL_BOLD) > _width(text, 11, ARIAL)


def test_fits_one_row_is_stricter_in_bold():
    from jobagent.cv.measure import USABLE_PT, _width, ARIAL, fits_one_row
    # A line sized to sit just inside the limit in regular must be refused in bold.
    text = "x" * 200
    while _width(text, 11, ARIAL) > USABLE_PT:
        text = text[:-1]
    assert fits_one_row(text, 11) is True
    assert fits_one_row(text, 11, bold=True) is False


def test_the_real_job_heading_that_shipped_broken_is_refused():
    # 406.1pt of content against a 405.4pt budget: over by 0.7pt, which is why exactly
    # one word dropped. Six of his masters shipped this on every CV generated from them.
    from jobagent.cv.measure import fits_before_tab
    broken = [("Director of AI & Robotics / Chief Researcher", 11, True),
              ("  ·  Contoso Labs (hardware spin-off), Tokyo", 10.5, False),
              ("May 2020 – Mar 2022", 9.5, True)]
    assert fits_before_tab(broken) is False

    fixed = [("Director of AI & Robotics / Chief Researcher", 11, True),
             ("  ·  Contoso Labs Ltd., Tokyo", 10.5, False),
             ("May 2020 – Mar 2022", 9.5, True)]
    assert fits_before_tab(fixed) is True
