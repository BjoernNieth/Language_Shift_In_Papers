"""Tests for language_shift.download with a fake fetch_paper (no network).

    uv run pytest tests/test_download.py -v
"""

import csv
import threading
import time
import http.client
import io
import urllib.error
from email.message import Message
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import polars as pl
import pytest

from language_shift import arxiv_source
from language_shift.arxiv_source import CutOff, NotLatex, SourceNotAvailable, TemporaryError
from language_shift.download import MAX_TRIES, run, try_paper
from language_shift.flatten import OutsidePathError
from language_shift.record import read_record

# two strata with 6 candidates each; ids name what the fake arXiv answers
IDS = {("cs", 2020, 5): ["a1", "pdf2", "a3", "gone4", "a5", "a6"],
       ("math", 2020, 5): ["b1", "b2", "bad3", "b4", "b5", "b6"]}
CANDIDATES = pl.DataFrame([{"field": f, "year": y, "month": m, "rank": r, "id": i, "version": "v2",
                            "subfield": f}
                           for (f, y, m), ids in IDS.items() for r, i in enumerate(ids, 1)])


class FakeArxiv:
    def __init__(self, stop_after=None):
        self.calls, self.stop_after = [], stop_after

    def __call__(self, arxiv_id, version):
        assert version == "v2"
        if self.stop_after is not None and len(self.calls) == self.stop_after:
            raise KeyboardInterrupt  # the user presses Ctrl-C
        self.calls.append(arxiv_id)
        if arxiv_id.startswith("pdf"):
            raise NotLatex(arxiv_id)
        if arxiv_id.startswith("gone"):
            raise SourceNotAvailable(arxiv_id)
        if arxiv_id.startswith("bad"):
            raise ValueError("odd archive")
        return SimpleNamespace(main_files=["main.tex"], kind="tar")


def record(path):
    return [(r["id"], r["status"], r["use"]) for r in read_record(path)]


def fake_parse(dir_name, min_words):
    """ids starting with s parse short, with m miss an include file; everything else is usable"""
    assert min_words == 1000
    if dir_name.startswith("s"):
        return "short", "700"
    if dir_name.startswith("m"):
        return "missing_includes", ""
    return "yes", ""


def go(path, n, fetch=None, parse=fake_parse, candidates=CANDIDATES, **kw):
    with ThreadPoolExecutor(2) as pool:
        run(candidates, n, path, fetch=fetch or FakeArxiv(), parse=parse, executor=pool, min_words=1000, **kw)


def one_month(*ids):
    return pl.DataFrame([{"field": "cs", "year": 2020, "month": 5, "rank": r, "id": i, "version": "v2",
                          "subfield": "cs.CL"} for r, i in enumerate(ids, 1)])


def test_a_paper_without_documentclass_is_not_latex():
    paper = SimpleNamespace(main_files=[], kind="unknown")
    assert try_paper("x1", "v1", lambda i, v: paper) == ("no_tex", "unknown")


def test_takes_candidates_in_rank_order_until_n_usable(tmp_path):
    arxiv = FakeArxiv()
    go(tmp_path / "papers.csv", 3, arxiv)
    rows = record(tmp_path / "papers.csv")
    cs = [r for r in rows if r[0] in IDS[("cs", 2020, 5)]]
    assert cs == [("a1", "latex", "yes"), ("pdf2", "pdf_only", "pdf_only"), ("a3", "latex", "yes"),
                  ("gone4", "no_source", "no_source"), ("a5", "latex", "yes")]
    math = [r for r in rows if r[0] in IDS[("math", 2020, 5)]]
    assert math == [("b1", "latex", "yes"), ("b2", "latex", "yes"), ("bad3", "error", "error"),
                    ("b4", "latex", "yes")]
    assert "a6" not in arxiv.calls and "b5" not in arxiv.calls


def test_fields_take_turns(tmp_path):
    arxiv = FakeArxiv()
    go(tmp_path / "papers.csv", 3, arxiv)
    assert arxiv.calls[:4] == ["a1", "b1", "pdf2", "b2"]


def test_unusable_papers_are_replaced_by_the_next_candidates(tmp_path):
    arxiv = FakeArxiv()
    go(tmp_path / "papers.csv", 3, arxiv, candidates=one_month("a1", "s2", "m3", "a4", "a5", "a6"))
    rows = read_record(tmp_path / "papers.csv")
    assert [(r["id"], r["use"], r["use_detail"]) for r in rows] == [
        ("a1", "yes", ""), ("s2", "short", "700"), ("m3", "missing_includes", ""), ("a4", "yes", ""),
        ("a5", "yes", "")]
    assert "a6" not in arxiv.calls


def test_a_recorded_latex_paper_without_use_is_parsed_not_fetched(tmp_path):
    path = tmp_path / "papers.csv"
    old = ["field", "year", "month", "rank", "id", "version", "subfield", "status", "detail", "date"]
    with open(path, "w", newline="") as f:  # a record from before the use column
        w = csv.DictWriter(f, old)
        w.writeheader()
        for rank, i, status in [(1, "a1", "latex"), (2, "pdf2", "pdf_only")]:
            w.writerow({"field": "cs", "year": 2020, "month": 5, "rank": rank, "id": i, "version": "v2",
                        "subfield": "cs", "status": status, "detail": "", "date": "2026-11-30"})
    parsed, arxiv = [], FakeArxiv()

    def parse(dir_name, min_words):
        parsed.append(dir_name)
        return fake_parse(dir_name, min_words)

    go(path, 2, arxiv, parse, candidates=one_month("a1", "pdf2", "a3", "a4"))
    assert arxiv.calls == ["a3"] and sorted(parsed) == ["a1v2", "a3v2"]
    assert record(path) == [("a1", "latex", "yes"), ("pdf2", "pdf_only", "pdf_only"), ("a3", "latex", "yes")]


@pytest.mark.parametrize("ids, n, queue_size, fetched_before_any_result", [
    (("a1", "s2", "a3"), 2, 12, ["a1", "s2"]),          # 2 queued = n: a3 waits until s2 turns out short
    (("a1", "a2", "a3", "a4", "a5"), 5, 2, ["a1", "a2"]),  # a full queue waits too
])
def test_queued_papers_are_not_overtaken(tmp_path, ids, n, queue_size, fetched_before_any_result):
    arxiv, release, seen = FakeArxiv(), threading.Event(), []

    def parse(dir_name, min_words):
        release.wait()
        if not seen:
            seen.append(list(arxiv.calls))
        return fake_parse(dir_name, min_words)

    threading.Timer(0.3, release.set).start()
    go(tmp_path / "papers.csv", n, arxiv, parse, candidates=one_month(*ids), queue_size=queue_size)
    assert seen[0] == fetched_before_any_result
    assert sum(u == "yes" for _, _, u in record(tmp_path / "papers.csv")) == n


def test_ctrl_c_keeps_finished_results_and_a_rerun_matches(tmp_path):
    path = tmp_path / "papers.csv"
    with pytest.raises(KeyboardInterrupt):
        go(path, 3, FakeArxiv(stop_after=3))
    first = record(path)
    assert [i for i, _, _ in first] == ["a1", "b1", "pdf2"]  # every download made is recorded
    second = FakeArxiv()
    go(path, 3, second)
    assert "a1" not in second.calls and "b1" not in second.calls and "pdf2" not in second.calls
    once = tmp_path / "once.csv"
    go(once, 3)
    assert sorted(record(path)) == sorted(record(once))


def test_raising_n_later_reuses_every_decision(tmp_path):
    path = tmp_path / "papers.csv"
    go(path, 2)
    first = record(path)
    arxiv, parsed = FakeArxiv(), []

    def parse(dir_name, min_words):
        parsed.append(dir_name)
        return fake_parse(dir_name, min_words)

    go(path, 3, arxiv, parse)
    assert record(path)[:len(first)] == first
    assert not set(arxiv.calls) & {i for i, _, _ in first}
    assert sorted(parsed) == ["a5v2", "b4v2"]
    assert sum(u == "yes" for _, _, u in record(path)) == 6


def test_running_out_of_candidates_waits_for_pending_results(tmp_path, capsys):
    go(tmp_path / "papers.csv", 2, candidates=one_month("a1", "s2"))
    assert record(tmp_path / "papers.csv") == [("a1", "latex", "yes"), ("s2", "latex", "short")]
    assert "out of candidates with 1/2 usable" in capsys.readouterr().out


def test_a_worker_error_stops_the_run_after_writing_the_record(tmp_path):
    def parse(dir_name, min_words):
        if dir_name == "x3v2":
            time.sleep(0.2)
            raise OutsidePathError("x3: includes ../secret")
        return fake_parse(dir_name, min_words)

    path = tmp_path / "papers.csv"
    with pytest.raises(OutsidePathError):
        go(path, 3, parse=parse, candidates=one_month("a1", "a2", "x3", "a4"))
    assert ("a1", "latex", "yes") in record(path)


def test_lasting_failures_stop_the_run_without_recording(tmp_path):
    def fetch(arxiv_id, version):
        raise TemporaryError("HTTP 503")

    waits = []
    with pytest.raises(SystemExit):
        go(tmp_path / "papers.csv", 3, fetch, sleep=waits.append)
    assert len(waits) == MAX_TRIES and max(waits) == 600
    assert record(tmp_path / "papers.csv") == []


def test_a_temporary_failure_retries_the_same_paper():
    answers = [TemporaryError("HTTP 503", retry_after=7), TemporaryError("timeout"),
               SimpleNamespace(main_files=["main.tex"], kind="tar")]
    waits = []

    def fetch(arxiv_id, version):
        a = answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a

    assert try_paper("x1", "v1", fetch, waits.append) == ("latex", "main.tex")
    assert waits == [7, 30]  # the server's Retry-After, then the second backoff step


def test_a_file_that_keeps_breaking_off_is_recorded_as_error_and_skipped():
    def fetch(arxiv_id, version):
        raise CutOff("x1v1: cut off after 20 MB of 94 MB")

    waits = []
    status, detail = try_paper("x1", "v1", fetch, waits.append)
    assert status == "error" and "cut off" in detail and len(waits) == MAX_TRIES - 1


def test_incomplete_read_becomes_cut_off(tmp_path, monkeypatch):
    def get(url):
        raise http.client.IncompleteRead(b"x" * 2_000_000, 8_000_000)

    monkeypatch.setattr(arxiv_source, "_get", get)
    with pytest.raises(CutOff, match="2 MB of 10 MB"):
        arxiv_source.download_source("x1", data_dir=tmp_path)


@pytest.mark.parametrize("code, body, error", [
    (404, b"", SourceNotAvailable), (410, b"", SourceNotAvailable),
    (403, b"the source for cs/0608071v1 is not publicly available", SourceNotAvailable),
    (403, b"Access denied", TemporaryError), (503, b"", TemporaryError), (429, b"", TemporaryError)])
def test_http_errors_are_sorted_into_permanent_and_temporary(tmp_path, monkeypatch, code, body, error):
    def get(url):
        headers = Message()
        headers["Retry-After"] = "30"
        raise urllib.error.HTTPError(url, code, "x", headers, io.BytesIO(body))

    monkeypatch.setattr(arxiv_source, "_get", get)
    with pytest.raises(error) as e:
        arxiv_source.download_source("1811.01990", "v1", tmp_path)
    if error is TemporaryError:
        assert e.value.retry_after == 30
