"""Tests for language_shift.parse on a small paper written in each test.

    uv run pytest tests/test_parse.py -v
"""

import json
import time
from pathlib import Path

import polars as pl
import pytest

import language_shift.parse as parse
from language_shift.flatten import OutsidePathError
from language_shift.record import write_record

PAPER = r"""\documentclass{article}
\newcommand{\R}{\mathbb{R}}
\begin{document}
\title{On $\R$}
\maketitle
% a note in the body
%
\iffalse
old one

old two
\fi
We study $x \in \R$ and $y$ in the space \R. \cite{a}\footnote{Known since \cite{b} for $x$.}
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
    for name in ["ROWS_DIR", "TIKZ_DIR", "MATH_DIR", "COMMENTS_DIR", "PROSE_DIR", "FOOTNOTES_DIR"]:
        monkeypatch.setattr(parse, name, tmp_path / "out" / name)
    return tmp_path / "out"


def test_counts_are_for_the_body_without_the_appendix(tmp_path, out):
    paper = tmp_path / "1234.5678v1"
    paper.mkdir()
    (paper / "main.tex").write_text(PAPER)
    row = parse.parse_paper(paper)
    assert row["status"] == "ok" and row["main"] == "main.tex"
    assert row["comments"] == 2  # the appendix note is not counted
    assert row["comment_words"] == 9 and row["comment_lines"] == 3  # the empty line in \\iffalse is no line
    assert row["tikz"] == 1 and row["tikz_inline"] == 1 and row["includegraphics"] == 1
    # title $\R$, $x \in \R$, $y$, the caption's $w$, the table's $t$; not the TikZ $z$, not the appendix
    assert row["math_inline"] == 6 and row["math_display"] == 1  # with the footnote's $x$
    assert row["footnotes"] == 1 and row["footnote_words"] == 3  # Known since for
    notes = [json.loads(line) for line in (out / "FOOTNOTES_DIR" / "1234.5678v1.jsonl").read_text().splitlines()]
    assert notes == [{"latex": "Known since CITEREF for MATHEXPR.", "text": "Known since CITEREF for MATHEXPR."}]
    assert "Known" not in (out / "PROSE_DIR" / "1234.5678v1.txt").read_text()
    assert row["macros_defined"] == 1 and row["macro_uses"] == 3  # in the body, not the appendix
    assert row["prose_words"] == 8  # We study and in the space R and; placeholders not counted
    # in the prose only: $x \in \R$, $y$, the equation, \cite{a}; not the footnote, the caption, the title
    assert (row["prose_math_inline"], row["prose_math_display"], row["prose_cites"], row["prose_refs"]) == (2, 1, 1, 0)
    assert json.loads((out / "ROWS_DIR" / "1234.5678v1.json").read_text()) == row
    assert (out / "TIKZ_DIR" / "1234.5678v1.jsonl").read_text().count("\n") == 2
    assert (out / "MATH_DIR" / "1234.5678v1.jsonl").read_text().count("\n") == 7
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


def test_the_sample_is_the_papers_in_use(tmp_path, monkeypatch):
    rows = [("cs", 2020, 1, 2, "b", "v1", "latex", "short"), ("cs", 2020, 1, 1, "a", "v1", "latex", "yes"),
            ("cs", 2020, 1, 3, "cs/0101001", "v3", "latex", "yes"), ("cs", 2020, 1, 4, "d", "v1", "latex", ""),
            ("cs", 2020, 1, 5, "e", "v1", "pdf_only", "pdf_only")]
    path = tmp_path / "papers.csv"
    write_record(path, [{"field": f, "year": y, "month": m, "rank": r, "id": i, "version": v, "subfield": "cs.CL",
                         "status": s, "detail": "", "date": "", "use": u, "use_detail": ""}
                        for f, y, m, r, i, v, s, u in rows])
    monkeypatch.setattr(parse, "PAPERS_CSV", path)
    papers = parse.sample_papers()
    assert papers["dir"].to_list() == ["av1", "cs_0101001v3"]
    assert papers.columns == ["field", "year", "month", "subfield", "dir"]


@pytest.mark.parametrize("row, expected", [
    ({"status": "ok", "prose_words": 1000}, ("yes", "")),
    ({"status": "ok", "prose_words": 999}, ("short", "999")),
    ({"status": "pdf_wrapper"}, ("pdf_wrapper", "")),
    ({"status": "missing_includes", "missing_includes": 2}, ("missing_includes", "")),
    ({"status": "subfiles"}, ("subfiles", "")),
    ({"status": "not_english"}, ("not_english", "")),
    ({"status": "no_main"}, ("no_main", "")),
    ({"status": "error: X: y"}, ("parse_error", "error: X: y")),
])
def test_usability(row, expected):
    assert parse.usability(row, 1000) == expected


def test_a_short_paper_keeps_its_row_but_no_prose(tmp_path, out, monkeypatch):
    unpacked = tmp_path / "sources" / "unpacked"
    (unpacked / "1234.5678v1").mkdir(parents=True)
    (unpacked / "1234.5678v1" / "main.tex").write_text(PAPER)
    monkeypatch.setattr(parse, "DATA_DIR", tmp_path / "sources")
    assert parse.parse_for_sample("1234.5678v1", 1000) == ("short", "8")
    assert (out / "ROWS_DIR" / "1234.5678v1.json").exists()
    assert not (out / "PROSE_DIR" / "1234.5678v1.txt").exists()
    assert parse.parse_for_sample("1234.5678v1", 5) == ("yes", "")
    assert (out / "PROSE_DIR" / "1234.5678v1.txt").exists()


def test_min_prose_words_comes_from_the_config():
    assert parse.MIN_PROSE_WORDS == 1000


def test_a_macro_expansion_that_does_not_stop_is_a_failed_paper(tmp_path, out):
    paper = tmp_path / "1234.5679v1"
    paper.mkdir()
    (paper / "main.tex").write_text("\\documentclass{article}\n\\newcommand{\\a}{x\\b}\n"
                                    "\\newcommand{\\b}{y\\a}\n\\begin{document}\n\\a\n\\end{document}\n")
    row = parse.parse_paper(paper)
    assert row["status"].startswith("error: MacroExpansionError: macro expansion: still changing after")


def _paper(tmp_path, body: str, files: dict | None = None) -> Path:
    paper = tmp_path / "2401.00001v1"
    paper.mkdir()
    (paper / "main.tex").write_text(f"\\documentclass{{article}}\n\\begin{{document}}\n{body}\n\\end{{document}}\n")
    for name, text in (files or {}).items():
        (paper / name).write_text(text)
    return paper


@pytest.mark.parametrize("body, files, status", [
    (" ".join(["Il existe trois constantes pouvant dépendre de la suite telles que lorsque la suite converge."] * 80),
     None, "not_english"),
    ("Text.\n\\input{gone}", None, "missing_includes"),
    ("Text.\n\\subfile{intro}", {"intro.tex": "Intro text."}, "subfiles"),
    ("\\includepdf[pages=1-last]{paper.pdf}", None, "pdf_wrapper"),
])
def test_incomplete_or_unreadable_sources_are_excluded(tmp_path, out, body, files, status):
    paper = _paper(tmp_path, body, files)
    (out / "PROSE_DIR").mkdir(parents=True)
    (out / "PROSE_DIR" / f"{paper.name}.txt").write_text("from an earlier parse")
    row = parse.parse_paper(paper)
    assert row["status"] == status
    assert not (out / "PROSE_DIR" / f"{paper.name}.txt").exists()  # no stale prose for the tagger
    assert not parse.is_ok(paper.name)


def test_a_commented_subfile_and_a_complete_paper_are_ok(tmp_path, out):
    paper = _paper(tmp_path, "Text \\input{sec}.\n% \\subfile{old}\n", {"sec.tex": "more"})
    assert parse.parse_paper(paper)["status"] == "ok" and parse.is_ok(paper.name)


def test_a_paper_that_parses_too_long_is_a_parse_error(tmp_path, out, monkeypatch):
    unpacked = tmp_path / "sources" / "unpacked"
    (unpacked / "1234.5678v1").mkdir(parents=True)
    monkeypatch.setattr(parse, "DATA_DIR", tmp_path / "sources")

    def hang(paper_dir):
        time.sleep(30)  # e.g. a regex that backtracks for ever

    monkeypatch.setattr(parse, "run", hang)
    started = time.monotonic()
    use, detail = parse.parse_for_sample("1234.5678v1", 1000, timeout=1)
    assert time.monotonic() - started < 5
    assert use == "parse_error" and "TimeoutError" in detail


def test_a_short_english_paper_is_short_not_another_language(tmp_path, out):
    # lingua guesses wildly on a few words ("We study the model." -> Tsonga): under 1,000 words it does not decide
    paper = _paper(tmp_path, "We study the model. The proof is short.")
    row = parse.parse_paper(paper)
    assert row["status"] == "ok" and parse.usability(row, 1000)[0] == "short"


def test_prose_refs_are_counted(tmp_path, out):
    row = parse.parse_paper(_paper(tmp_path, r"See Section~\ref{s} and \cite{a} for $x$."))
    assert (row["prose_math_inline"], row["prose_math_display"], row["prose_cites"], row["prose_refs"]) == (1, 0, 1, 1)
