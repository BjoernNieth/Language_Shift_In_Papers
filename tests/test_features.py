"""Tests for language_shift.features: the feature sources and their combination.

    uv run pytest tests/test_features.py -v
"""

import json

import polars as pl
import pytest

from language_shift import features


def _row(rows_dir, paper, **counts):
    rows_dir.mkdir(exist_ok=True)
    (rows_dir / f"{paper}.json").write_text(json.dumps({"id": paper, "status": "ok", **counts}))


COUNTS = {"prose_words": 2000, "prose_math_inline": 40, "prose_math_display": 6, "prose_cites": 10, "prose_refs": 0}


def test_prose_rates_are_per_1000_prose_words(tmp_path, monkeypatch):
    monkeypatch.setattr(features, "ROWS_DIR", tmp_path)
    _row(tmp_path, "a", **COUNTS)
    out = features.prose_rates(["a"])
    assert out.to_dicts() == [{"paper": "a", "inline_math": 20.0, "display_math": 3.0, "cite": 5.0, "ref": 0.0}]


def test_a_counts_row_without_the_prose_counts_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(features, "ROWS_DIR", tmp_path)
    _row(tmp_path, "old", prose_words=2000)  # parsed before 2026-12-03
    with pytest.raises(KeyError):
        features.prose_rates(["old"])


SAMPLE = pl.DataFrame({"field": ["cs", "math"], "year": [2020, 2024], "month": [1, 2], "rank": [0, 0],
                       "subfield": ["cs.CL", "math.AG"], "dir": ["a", "b"]})


def test_combined_joins_every_source_on_the_paper(monkeypatch):
    monkeypatch.setattr(features, "sample_papers", lambda: SAMPLE)
    monkeypatch.setattr(features, "SOURCES", {
        "one": lambda papers: pl.DataFrame({"paper": ["b", "a"], "x": [2.0, 1.0]}),
        "two": lambda papers: pl.DataFrame({"paper": ["a", "b"], "y": [3.0, 4.0]})})
    out = features.combined()
    assert out.select("paper", "field", "year", "x", "y").to_dicts() == [
        {"paper": "a", "field": "cs", "year": 2020, "x": 1.0, "y": 3.0},
        {"paper": "b", "field": "math", "year": 2024, "x": 2.0, "y": 4.0}]


def test_a_paper_missing_from_a_source_fails(monkeypatch):
    monkeypatch.setattr(features, "sample_papers", lambda: SAMPLE)
    monkeypatch.setattr(features, "SOURCES", {"one": lambda papers: pl.DataFrame({"paper": ["a"], "x": [1.0]})})
    with pytest.raises(ValueError, match="one: 1 of 2 papers missing"):
        features.combined()


def test_the_same_column_in_two_sources_fails(monkeypatch):
    monkeypatch.setattr(features, "sample_papers", lambda: SAMPLE)
    both = lambda papers: pl.DataFrame({"paper": ["a", "b"], "x": [1.0, 2.0]})  # noqa: E731
    monkeypatch.setattr(features, "SOURCES", {"one": both, "two": both})
    with pytest.raises(ValueError, match="x"):
        features.combined()
