"""Tests for language_shift.latex_text: one small LaTeX input per step, written by hand.

    uv run pytest tests/test_latex_text.py -v
"""

import pytest

from language_shift import latex_text as lt


def text(step, latex: str) -> str:
    return step(latex)[0]


def test_appendix_is_cut():
    assert text(lt.drop_appendix, "Main.\n\\appendix\n\\section{A} App.") == "Main.\n"
    assert text(lt.drop_appendix, "Main.\\begin{appendices}App.\\end{appendices}") == "Main."


def test_front_matter_goes_but_the_abstract_stays():
    latex = "\\title{T}\\author{A \\and B}\\maketitle\n\\begin{abstract}ABS\\end{abstract}" \
            "\\begin{keywords}K\\end{keywords}"
    out = text(lt.drop_front_matter, latex)
    assert out.strip() == "\\begin{abstract}ABS\\end{abstract}"


def test_tikz_is_taken_out_and_kept():
    out, removed, _ = lt.extract_tikz("A \\begin{tikzpicture}\\draw (0,0) -- ($(1,1)$);\\end{tikzpicture} B")
    assert out == "A  B" and removed == ["\\begin{tikzpicture}\\draw (0,0) -- ($(1,1)$);\\end{tikzpicture}"]


def test_floats_and_captions_go_nested_tables_too():
    latex = ("Before. \\begin{table}\\caption{CAP}\\begin{tabular}{l}\\begin{tabular}{l}x\\end{tabular}"
             "\\end{tabular}\\end{table} After \\includegraphics[width=2cm]{f.png} and \\caption{LOOSE}.")
    assert text(lt.drop_floats, latex) == "Before.  After  and ."


@pytest.mark.parametrize("env", ["verbatim", "verbatim*", "Verbatim", "lstlisting", "alltt"])
def test_code_environments_go(env):
    assert text(lt.drop_floats, f"a \\begin{{{env}}} echo $HOME \\end{{{env}}} b") == "a  b"


@pytest.mark.parametrize("latex, expected", [
    ("Run \\verb|ls $HOME| now.", "Run  now."),
    ("Run \\verb*+a b+ and \\verb!$x! now.", "Run  and  now."),
    ("Broken \\verb|oops\nlater $a$.", "Broken \nlater $a$."),  # \verb never crosses a line end
    ("\\verbatim and \\verb", "\\verbatim and \\verb"),        # not \verb with a delimiter
])
def test_inline_verb_goes(latex, expected):
    assert text(lt.drop_floats, latex) == expected


def test_layout_commands_and_lengths_go():
    assert text(lt.drop_layout, "a\\vspace{3mm} b \\vskip 1.truecm c \\pagestyle{fancy}d") == "a b  c d"


def test_headings_go_with_their_title():
    assert text(lt.drop_headings, "\\section*{Intro}\nText. \\paragraph{Setup.} More.") == "\nText.  More."


def test_footnotes_leave_the_prose():
    out, notes, _ = lt.drop_footnotes("We do it.\\footnote{A note.} Really.\\footnote[7]{Numbered.}\n\nNext.")
    assert out == "We do it. Really.\n\nNext."
    assert notes == ["A note.", "Numbered."]


def test_footnotemark_and_footnotetext():
    out, notes, _ = lt.drop_footnotes("A table\\footnotemark[2] here. \\footnotetext[2]{The note.} B.")
    assert out == "A table here.  B."
    assert notes == ["The note."]


def test_a_nested_footnote_stays_inside_its_outer_one():
    out, notes, _ = lt.drop_footnotes("A\\footnote{outer \\footnote{inner} end} B")
    assert out == "A B"
    assert notes == ["outer \\footnote{inner} end"]


def test_plain_text():
    latex = ("We use \\textit{deep}~nets -- see ``this'' by M\\\"uller \\href{http://x}{here}.\n\n"
             "\\begin{itemize}\\item One. \\item Two.\\end{itemize}\n\nMATHEXPR,\n\nwhere it holds.")
    assert text(lt.to_plain_text, latex) == (
        "We use deep nets – see “this” by Müller here.\n\nOne. Two. MATHEXPR, where it holds.")


@pytest.mark.parametrize("heading", [
    r"\appendix", r"\begin{appendices}", r"\section{Appendix}", r"\section*{Appendix A: Proofs}",
    r"\section {APPENDIX}", r"\chapter{Appendices}", r"\subsection[App]{Appendix}", r"\section{Appendix}\label{x}"])
def test_appendix_starts_at_any_appendix_heading(heading):
    text, removed, _ = lt.drop_appendix("Body text.\n" + heading + "\nProof.\n")
    assert text == "Body text.\n" and "Proof." in removed[0]


@pytest.mark.parametrize("heading", [r"\section{Appendicitis in mice}", r"\section{An appendix-free method}",
                                     r"\section{Results}"])
def test_other_headings_are_no_appendix(heading):
    text, removed, _ = lt.drop_appendix("Body text.\n" + heading + "\nMore.\n")
    assert "More." in text and removed == []


def test_front_matter_of_other_templates_goes_too():
    latex = ("\\altaffiltext{1}{Dept. of Physics} \\ead{a@b.c} \\pagerange{1--10} \\pubyear{2020}\n"
             "\\markboth{A. Author}{A Title} \\curraddr{Somewhere} \\begin{icmlauthorlist}X\\end{icmlauthorlist}\n"
             "\\begin{abstract}ABS\\end{abstract}")
    assert text(lt.drop_front_matter, latex).split() == ["\\begin{abstract}ABS\\end{abstract}"]


def test_environments_with_a_space_or_line_break_before_the_brace_are_found():
    latex = "A \\begin {figure}[h] F \\end {figure} B \\begin\n{table*} T \\end\n{table*} C"
    assert text(lt.drop_floats, latex).split() == ["A", "B", "C"]
