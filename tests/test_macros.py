"""Tests for language_shift.latex_macros on tests/fixtures/macros/<case>/.

Each case has input.tex (definitions + uses), expected.tex (written by hand from LaTeX's rules:
definitions removed, every use expanded) and expected_skipped.txt (name<TAB>reason per line).

    uv run pytest tests/test_macros.py -v
"""

from pathlib import Path

import pytest

from language_shift.latex_macros import expand_document

FIX = Path(__file__).parent / "fixtures" / "macros"
CASES = sorted(p.parent.name for p in FIX.glob("*/expected.tex"))


@pytest.mark.parametrize("case", CASES)
def test_expansion_matches_expected_file(case):
    root = FIX / case
    text, skipped = expand_document((root / "input.tex").read_text(encoding="utf-8"))
    assert text == (root / "expected.tex").read_text(encoding="utf-8")
    expected = [tuple(line.split("\t")) for line in
                (root / "expected_skipped.txt").read_text(encoding="utf-8").splitlines()]
    assert skipped == expected



def test_tex_programming_is_skipped_and_left_in_place():
    text, skipped = expand_document(
        "\\renewcommand{\\section}{\\@startsection{section}{1}{\\z@}{1ex}{1ex}{\\bf}}\n"
        "\\def\\R{\\ifmmode\\mathbb{R}\\else$\\mathbb{R}$\\fi}\n"
        "\\newcommand{\\hide}[1]{\\iffalse #1\\fi}\n"
        "\\section{Intro} \\R{} and \\hide{secret}\n")
    assert text == "\\section{Intro} \\R{} and \\iffalse secret\\fi \n"
    assert skipped == [("section", "TeX programming (\\@startsection)"), ("R", "TeX programming (\\ifmmode)")]



def test_a_macro_that_uses_itself_is_skipped():
    text, skipped = expand_document("\\renewcommand{\\Phi}{\\textbf{\\Phi}}\n$\\Phi$\n")
    assert text == "$\\Phi$\n" and skipped == [("Phi", "uses itself")]



def test_no_glued_words_after_macros_without_arguments():
    text, _ = expand_document("\\newcommand{\\method}{FooNet\\xspace}\n\\newcommand{\\etal}{et al.}\n"
                              "We propose \\method which beats \\method. Smith \\etal on this.\n")
    assert text == "We propose FooNet which beats FooNet. Smith et al. on this.\n"


def test_deep_but_finite_nesting_is_expanded_completely():
    # a chain of 12 macros, used inside its own arguments: more rounds than the old limit of 10
    defs = "".join(f"\\newcommand{{\\m{chr(97 + i)}}}{{\\m{chr(98 + i)}}}\n" for i in range(11))
    defs += "\\newcommand{\\ml}{END}\n\\newcommand{\\w}[1]{(#1)}\n"
    text, _ = expand_document(defs + "\\w{\\w{\\w{\\ma}}}\n")
    assert text.replace(" ", "").strip() == "(((END)))"


def test_macros_that_use_each_other_are_a_failure_not_a_silent_stop():
    from language_shift.latex_macros import MacroExpansionError
    with pytest.raises(MacroExpansionError, match="grew over"):
        expand_document("\\newcommand{\\a}{\\b\\b}\n\\newcommand{\\b}{\\a\\a}\n\\a\n")  # doubles each round
    with pytest.raises(MacroExpansionError, match="still changing after"):
        expand_document("\\newcommand{\\a}{\\b}\n\\newcommand{\\b}{\\a}\n\\a\n")
