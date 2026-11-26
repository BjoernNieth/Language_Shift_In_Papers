"""Tests for language_shift.parse on a small paper written in each test.

    uv run pytest tests/test_parse.py -v
"""

import json
from pathlib import Path

import pytest

import language_shift.parse as parse
from language_shift.flatten import OutsidePathError

PAPER = r"""\documentclass{article}
\newcommand{\R}{\mathbb{R}}
\begin{document}
\title{On $\R$}
\maketitle
% a note in the body
We study $x \in \R$ and $y$ in the space \R. \cite{a}
\begin{equation} x = y \end{equation}
\begin{figure}\begin{tikzpicture}\draw (0,0) -- (1,1) node {$z$};
\end{tikzpicture}\caption{A figure with $w$.}\end{figure}
\begin{table}\begin{tabular}{c} $t$ \end{tabular}\end{table}
\includegraphics{plot.pdf} and \tikz \draw (0,0) circle (1pt);
\appendix
% an appendix note
In the appendix $a$ and $b$ \R.
\begin{tikzpicture}\end{tikzpicture}
\end{document}
"""


@pytest.fixture
def out(tmp_path, monkeypatch):
    for name in ["ROWS_DIR", "TIKZ_DIR", "MATH_DIR", "COMMENTS_DIR", "PROSE_DIR"]:
        monkeypatch.setattr(parse, name, tmp_path / "out" / name)
    return tmp_path / "out"


def test_counts_are_for_the_body_without_the_appendix(tmp_path, out):
    paper = tmp_path / "1234.5678v1"
    paper.mkdir()
    (paper / "main.tex").write_text(PAPER)
    row = parse.parse_paper(paper)
    assert row["status"] == "ok" and row["main"] == "main.tex"
    assert row["comments"] == 1  # the appendix note is not counted
    assert row["tikz"] == 1 and row["tikz_inline"] == 1 and row["includegraphics"] == 1
    # title $\R$, $x \in \R$, $y$, the caption's $w$, the table's $t$; not the TikZ $z$, not the appendix
    assert row["math_inline"] == 5 and row["math_display"] == 1
    assert row["macros_defined"] == 1 and row["macro_uses"] == 3  # in the body, not the appendix
    assert row["prose_words"] == 8  # We study and in the space R and; placeholders not counted
    assert json.loads((out / "ROWS_DIR" / "1234.5678v1.json").read_text()) == row
    assert (out / "TIKZ_DIR" / "1234.5678v1.jsonl").read_text().count("\n") == 2
    assert (out / "MATH_DIR" / "1234.5678v1.jsonl").read_text().count("\n") == 6
    assert "MATHEXPR" in (out / "PROSE_DIR" / "1234.5678v1.txt").read_text()


def test_no_main_file_is_a_status(tmp_path, out):
    paper = tmp_path / "p"
    paper.mkdir()
    (paper / "main.tex").write_text("\\input amstex\n\\documentstyle{amsppt}\nTEXT\n\\enddocument\n")
    assert parse.parse_paper(paper) == {"id": "p", "status": "no_main"}


def test_an_include_outside_the_folder_stops(tmp_path, out):
    (tmp_path / "secret.tex").write_text("x")
    paper = tmp_path / "p"
    paper.mkdir()
    (paper / "main.tex").write_text("\\documentclass{article}\\begin{document}\n\\input{../secret}\n\\end{document}\n")
    with pytest.raises(OutsidePathError):
        parse.parse_paper(paper)
