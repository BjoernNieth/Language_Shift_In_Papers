"""Tests for language_shift.pipeline on tests/fixtures/pipeline/tiny/ (one line of each kind).

    uv run pytest tests/test_pipeline.py -v
"""

from pathlib import Path

import pytest

from language_shift import pipeline
from language_shift.pipeline import format_trace, load_step, run, run_from, run_step, write_trace

TINY = Path(__file__).parent / "fixtures" / "pipeline" / "tiny"


def test_steps_run_in_order_and_each_does_its_job():
    steps = {s.name: s for s in run(TINY)}
    assert list(steps) == ["flatten", "comments", "macros", "conditionals", "body",
                           "front_matter", "tikz", "floats", "layout", "math", "refs", "headings",
                           "footnotes", "plain_text", "language"]
    assert "See Table" in steps["flatten"].text
    assert "TODO" not in steps["comments"].text
    assert "GreatNet" in steps["macros"].text and "\\newcommand" not in steps["macros"].text
    assert "\\documentclass" not in steps["body"].text
    assert "HIDDEN-TEXT" not in steps["conditionals"].text
    assert "MATHEXPR" in steps["math"].text and "$" not in steps["math"].text
    final = "We train GreatNet on MATHEXPR data CITEREF. See Table XREF."
    assert steps["plain_text"].text.split() == final.split()


def test_trace_files_and_summary(tmp_path):
    steps = run(TINY)
    write_trace(steps, tmp_path)
    assert (tmp_path / "14_plain_text.tex").read_text() == steps[-1].text
    assert (tmp_path / "03_macros.removed.jsonl").read_text().count("\n") == 2  # two definitions
    summary = format_trace("tiny", steps)
    assert "main file: main.tex" in summary and "14 plain_text" in summary


def _tiny(monkeypatch):
    monkeypatch.setattr(pipeline, "paper_dir", lambda paper: TINY)


def test_one_step_runs_the_missing_earlier_steps_and_matches_the_full_run(tmp_path, monkeypatch):
    _tiny(monkeypatch)
    s = run_step("tiny", "macros", tmp_path)
    full = {x.name: x for x in run(TINY)}
    assert s.text == full["macros"].text
    assert sorted(p.name for p in (tmp_path / "tiny").glob("*.tex")) == [
        "01_flatten.tex", "02_comments.tex", "03_macros.tex"]  # nothing after the step


def test_a_step_reads_the_saved_previous_step_so_hand_edits_count(tmp_path, monkeypatch):
    _tiny(monkeypatch)
    run_step("tiny", "comments", tmp_path)
    saved = tmp_path / "tiny" / "02_comments.tex"
    saved.write_text(saved.read_text().replace("We train", "We EDITED train"))
    assert "We EDITED train GreatNet" in run_step("tiny", "macros", tmp_path).text


def test_run_from_and_load_step(tmp_path, monkeypatch):
    _tiny(monkeypatch)
    steps = run_from("tiny", "flatten", tmp_path)
    assert [s.name for s in steps] == pipeline.STEP_NAMES
    loaded = load_step("tiny", "macros", tmp_path)
    assert loaded.text == steps[2].text and len(loaded.removed) == 2


def test_an_unknown_step_name_is_refused(tmp_path):
    with pytest.raises(ValueError, match="unknown step"):
        run_step("tiny", "flattening", tmp_path)


def test_an_appendix_hidden_by_a_macro_does_not_cut_the_body(tmp_path):
    (tmp_path / "main.tex").write_text(
        "\\documentclass{article}\n\\newcommand{\\hide}[1]{\\iffalse #1\\fi}\n\\begin{document}\n"
        "First part.\n\\hide{\\appendix old proofs}\nMore body text.\n\\appendix\nReal appendix.\n"
        "\\end{document}\nAfter.\n")
    steps = {s.name: s for s in run(tmp_path)}
    assert "More body text." in steps["body"].text and "Real appendix" not in steps["body"].text
    removed = steps["body"].removed[0]
    assert "Real appendix." in removed["appendix"] and "\\newcommand" not in removed["preamble"]
    assert removed["after_end"] == "\nAfter.\n"
