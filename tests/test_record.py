"""Tests for language_shift.record: sample/papers.csv with the use column.

    uv run pytest tests/test_record.py -v
"""

import csv

import pytest

from language_shift import record as rec
from language_shift.record import FIELDS, read_record, write_record

OLD = ["field", "year", "month", "rank", "id", "version", "subfield", "status", "detail", "date"]


def row(i, status, **extra):
    return {"field": "cs", "year": "2020", "month": "5", "rank": str(i), "id": f"p{i}", "version": "v1",
            "subfield": "cs.CL", "status": status, "detail": "", "date": "2026-11-30", **extra}


def test_an_old_record_gets_use_from_the_download_status(tmp_path):
    path = tmp_path / "papers.csv"
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, OLD)
        w.writeheader()
        for i, s in enumerate(["latex", "pdf_only", "no_source", "no_tex", "error"], 1):
            w.writerow(row(i, s))
    rows = read_record(path)
    assert [r["use"] for r in rows] == ["", "pdf_only", "no_source", "no_tex", "error"]
    assert all(r["use_detail"] == "" for r in rows) and all(list(r) == FIELDS for r in rows)


def test_a_missing_record_is_empty(tmp_path):
    assert read_record(tmp_path / "papers.csv") == []


def test_write_then_read_round_trips(tmp_path):
    rows = [row(1, "latex", use="yes", use_detail=""), row(2, "latex", use="short", use_detail="742")]
    path = tmp_path / "sample" / "papers.csv"
    write_record(path, rows)
    assert read_record(path) == rows


def test_write_leaves_no_temp_file_and_keeps_the_old_file_if_writing_fails(tmp_path, monkeypatch):
    path = tmp_path / "papers.csv"
    write_record(path, [row(1, "latex", use="yes", use_detail="")])
    before = path.read_text()
    assert [p.name for p in tmp_path.iterdir()] == ["papers.csv"]

    def failing_writerows(self, rows):
        original(self, rows[:1])  # half written, then the disk is full
        raise OSError("disk full")

    original = csv.DictWriter.writerows
    monkeypatch.setattr(csv.DictWriter, "writerows", failing_writerows)
    with pytest.raises(OSError):
        write_record(path, [row(1, "latex", use="yes", use_detail=""), row(2, "pdf_only", use="pdf_only",
                                                                                use_detail="")])
    assert path.read_text() == before
    assert [p.name for p in tmp_path.iterdir()] == ["papers.csv"]
