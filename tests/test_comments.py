"""Tests for language_shift.latex_comments on tests/fixtures/comments/<case>/.

input.tex, expected.tex (written by hand from TeX's rules), expected_comments.json
([kind, text, line] per removed comment) and expected_problems.json ([message, line]).

    uv run pytest tests/test_comments.py -v
"""

import json
from pathlib import Path

import pytest

from functools import partial

from language_shift.latex_comments import remove_comments

remove_conditionals = partial(remove_comments, part="body")  # a text that is only the body

FIX = Path(__file__).parent / "fixtures" / "comments"
STEP = {"line_and_env": remove_comments, "conditionals": remove_conditionals}


@pytest.mark.parametrize("case", sorted(STEP))
def test_matches_expected_files(case):
    root = FIX / case
    text, comments, problems = STEP[case]((root / "input.tex").read_text(encoding="utf-8"))
    assert text == (root / "expected.tex").read_text(encoding="utf-8")
    assert [[c.kind, c.text, c.start_line] for c in comments] == \
        json.loads((root / "expected_comments.json").read_text(encoding="utf-8"))
    assert [[p.message, p.line] for p in problems] == \
        json.loads((root / "expected_problems.json").read_text(encoding="utf-8"))


def test_hide_macro_works_when_conditionals_run_after_macros():
    from language_shift.latex_macros import expand_document
    text, _ = expand_document("\\newcommand{\\hide}[1]{\\iffalse #1\\fi}\nA \\hide{secret} B\n")
    text, hidden, _ = remove_conditionals(text)
    assert "secret" not in text
    assert [c.text for c in hidden] == [" secret"]


def test_each_comment_knows_its_part_of_the_document():
    text = ("\\documentclass{article} % pre\n\\begin{document} % body1\nText % body2\n"
            "\\begin{verbatim}\nx = 1 % code, not a comment\n\\end{verbatim}\n"
            "\\appendix % app\n\\end{document}\n% after\n")
    out, comments, _ = remove_comments(text)
    assert [(c.text, c.part) for c in comments] == [
        (" pre", "preamble"), (" body1", "body"), (" body2", "body"), (" app", "appendix"),
        (" after", "after_end")]
    assert "x = 1 % code, not a comment" in out
    _, hidden, _ = remove_conditionals("A \\iffalse x\\fi B \\appendix C \\iffalse y\\fi")
    assert [(c.text, c.part) for c in hidden] == [(" x", "body"), (" y", "appendix")]


def test_each_comment_keeps_its_marker():
    text = ("\\excludecomment{draft}\n\\begin{document}\nA % note\n\\begin{comment}\nx\n\\end{comment}\n"
            "\\begin{draft}\ny\n\\end{draft}\n\\end{document}\n")
    _, comments, _ = remove_comments(text)
    assert [(c.marker, c.text) for c in comments] == [
        ("%", " note"), ("\\begin{comment}", "x\n"), ("\\begin{draft}", "y\n")]
    _, hidden, _ = remove_conditionals("A \\iffalse x\\fi B \\iftrue y\\else z\\fi")
    assert [(c.marker, c.text) for c in hidden] == [("\\iffalse", " x"), ("\\iftrue", " z")]


def test_a_literal_iffalse_block_is_one_comment_with_its_percent_signs():
    # 0704.0062v1: a table of percentages hidden with \iffalse
    text = ("\\begin{document}\nBefore.\n\\iffalse\nGene  6.76%  15.88%\nExon  37.13% % \\fi in a comment\n"
            "\\fi\nAfter. % real\nA \\iftrue kept\\else dropped 5%\n\\fi B\n\\end{document}\n")
    out, comments, _ = remove_comments(text)
    assert [(c.kind, c.marker, c.text, c.start_line, c.end_line) for c in comments] == [
        ("iffalse", "\\iffalse", "\nGene  6.76%  15.88%\nExon  37.13% % \\fi in a comment\n", 3, 6),
        ("line", "%", " real", 7, 7),
        ("iffalse", "\\iftrue", " dropped 5%\n", 8, 9)]
    assert out == "\\begin{document}\nBefore.\n\nAfter. A  kept B\n\\end{document}\n"


def test_an_iffalse_in_a_definition_is_left_for_after_macro_expansion():
    text = ("\\newcommand{\\hide}[1]{\\iffalse #1\\fi}\n\\let\\ifdraft\\iffalse\n"
            "\\newcommand{\\old}[1]{%\n\\iffalse\n#1\n\\fi}\n\\begin{document}\nA \\hide{x} B\n\\end{document}\n")
    out, comments, _ = remove_comments(text)
    assert [c.kind for c in comments] == ["line"]  # only the % after {
    assert "\\newcommand{\\hide}[1]{\\iffalse #1\\fi}" in out and "\\let\\ifdraft\\iffalse" in out
    assert "\\iffalse\n#1\n\\fi}" in out


def test_start_and_end_lines_of_environments_and_later_conditionals():
    text = "\\begin{document}\nA\n\\begin{comment}\nx\ny\n\\end{comment}\nB % c\n\\end{document}\n"
    _, comments, _ = remove_comments(text)
    assert [(c.kind, c.start_line, c.end_line) for c in comments] == [("env", 3, 6), ("line", 7, 7)]
    _, hidden, _ = remove_conditionals("A\n\\iffalse x\ny\n\\fi\nB \\iffalse z\\fi")
    assert [(c.start_line, c.end_line) for c in hidden] == [(2, 4), (5, 5)]


def test_plain_tex_form_of_a_comment_environment():
    text = ("\\excludecomment{draft}\n\\begin{document}\nA\n\\comment\nhidden one\n\\endcomment\n"
            "B \\draft\nhidden two\n\\enddraft\nC\n\\end{document}\n")
    out, comments, problems = remove_comments(text)
    assert [(c.marker, c.text, c.start_line, c.end_line) for c in comments] == [
        ("\\comment", "hidden one\n", 4, 6), ("\\draft", "hidden two\n", 7, 9)]
    assert out == "\\excludecomment{draft}\n\\begin{document}\nA\nB C\n\\end{document}\n" and problems == []


def test_an_own_comment_macro_is_no_plain_comment_environment():
    text = ("\\newcommand{\\comment}[1]{}\n\\long\\def\\comment#1\\endcomment{}\n\\begin{document}\n"
            "A \\comment{note} B\n\\end{document}\n")
    out, comments, problems = remove_comments(text)
    assert comments == [] and problems == [] and out == text  # left to the macro step


def test_a_block_gets_the_part_where_it_starts():
    _, hidden, _ = remove_conditionals("A \\iffalse x\\fi B \\iffalse y\\fi \\appendix C \\iffalse z\\fi")
    assert [(c.text, c.part) for c in hidden] == [(" x", "body"), (" y", "body"), (" z", "appendix")]
