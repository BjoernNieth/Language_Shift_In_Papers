import pytest

from language_shift.latex_math import MATH_TOKEN, replace_math


@pytest.mark.parametrize("blank", ["\n\n", "\n  \n", "\n\t\n", "\r\n\r\n", "\r\n \r\n"])
@pytest.mark.parametrize("opener, closer", [("$", "$"), ("\\(", "\\)")])
def test_unclosed_inline_math_stops_at_blank_line(blank, opener, closer):
    """A stray opener costs one problem; math after the blank line is still recognised."""
    text = f"a {opener}x{blank}prose b {opener}c{closer} d"
    out, maths, problems = replace_math(text)
    assert [m.latex for m in maths] == ["c"]
    assert out == f"a {opener}x{blank}prose b {MATH_TOKEN} d"
    assert [p.message for p in problems] == [f"no closing {closer}"]


@pytest.mark.parametrize("opener, closer", [("$", "$"), ("\\(", "\\)")])
def test_inline_math_spans_single_line_break(opener, closer):
    out, maths, problems = replace_math(f"a {opener}x +\n  y{closer} b")
    assert out == f"a {MATH_TOKEN} b"
    assert maths[0].latex == "x +\n  y"
    assert problems == []


def test_display_math_may_contain_blank_line():
    out, maths, problems = replace_math("a \\[ x\n\n= y \\] b")
    assert maths[0].latex == " x\n\n= y "
    assert problems == []
