"""Download the sample: per field and month, the first n usable papers by rank (n = papers_per_field_month).

    uv run python -m language_shift.download            # safe to rerun: continues where it stopped

One walk over the ranked candidates (data/sample/candidates.csv). For each candidate:
  - recorded in sample/papers.csv with a use value: taken as recorded;
  - recorded without use (LaTeX downloaded, not parsed yet, e.g. an interrupted run): parsed, no request to arXiv;
  - not recorded: downloaded (one connection, arXiv's pacing) and recorded; a LaTeX paper is then parsed.
Parsing runs in a pool of worker processes (parse.parse_for_sample) while the walk goes on. A paper is usable if it
parses with a complete source and at least min_prose_words words of prose (config.toml); any other paper is
replaced by the next candidate. A field-month takes its next candidate only while usable + queued papers < n, so
the result is the first n usable papers by rank, however the parses are timed. When it cannot go on, the walk waits
for the next parse result (no polling). The record is written atomically every flush_every results and on exit.
"""

from __future__ import annotations

import argparse
import datetime as dt
import time
import tomllib
from collections import Counter
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, Executor, Future, ProcessPoolExecutor, wait
from pathlib import Path

import polars as pl

from language_shift.arxiv_source import (CutOff, NotLatex, SourceNotAvailable, TemporaryError, fetch_paper,
                                         safe_name)
from language_shift.parse import MIN_PROSE_WORDS, parse_for_sample
from language_shift.sample import CONFIG, ROOT, update_candidates
from language_shift.record import FIELDS, read_record, write_record

RECORD = ROOT / "sample" / "papers.csv"
MAX_TRIES = 8


def try_paper(arxiv_id: str, version: str, fetch: Callable = fetch_paper,
              sleep: Callable = time.sleep) -> tuple[str, str]:
    """ Try to download a version of a paper and check wheter it is latex code """
    for attempt in range(MAX_TRIES):
        try:
            # Fetch the paper from ArXiv by the id
            paper = fetch(arxiv_id, version)
            if paper.main_files:
                return "latex", " ".join(map(str, paper.main_files))[:300]
            return "no_tex", paper.kind
        except NotLatex:
            return "pdf_only", ""
        except SourceNotAvailable as e:
            return "no_source", str(e)
        except TemporaryError as e:
            if isinstance(e, CutOff) and attempt == MAX_TRIES - 1:
                return "error", f"gave up after {MAX_TRIES} tries: {e}"
            wait = e.retry_after or min(15 * 2 ** attempt, 600)  # 15 s, 30 s, ... 10 min: ~26 min
            print(f"  {e}; waiting {wait:.0f} s (try {attempt + 1}/{MAX_TRIES})", flush=True)
            sleep(wait)
        except Exception as e:  # a bug or an odd archive: record it, don't stop the night's run
            return "error", f"{type(e).__name__}: {e}"[:300]
    raise SystemExit(f"{arxiv_id}{version}: arXiv keeps failing; stopped. Run again later to continue.")


def run(candidates: pl.DataFrame, n: int, record: Path, fetch: Callable = fetch_paper,
        sleep: Callable = time.sleep, parse: Callable[[str, int], tuple[str, str]] = parse_for_sample,
        executor: Executor | None = None, min_words: int = MIN_PROSE_WORDS, queue_size: int = 12,
        flush_every: int = 100) -> None:
    """The walk (module docstring). fetch, sleep, parse and executor can be replaced in tests; without an
    executor, run starts and stops a pool of 3 processes."""
    own_pool = executor is None
    pool = ProcessPoolExecutor(3) if own_pool else executor
    rows = read_record(record)
    by_id = {r["id"]: r for r in rows}
    walks = {key: part.sort("rank").iter_rows(named=True)
             for key, part in candidates.group_by("field", "year", "month", maintain_order=True)}
    keys = sorted(walks)
    usable, queued, exhausted = Counter(), Counter(), set()
    pending: dict[Future, tuple[tuple, dict]] = {}
    unsaved = 0

    def note(key: tuple, rec: dict, what: str) -> None:
        print(f"{key[0]} {key[1]}-{key[2]:02d} #{rec['rank']} {rec['id']}{rec['version']}: {what} "
              f"({usable[key]}/{n} usable, {queued[key]} queued)", flush=True)

    try:
        while True:
            took = False
            for key in keys:  # fields and months take turns
                if key in exhausted or usable[key] + queued[key] >= n or len(pending) >= queue_size:
                    continue
                cand = next(walks[key], None)
                if cand is None:
                    exhausted.add(key)
                    continue
                took = True
                rec = by_id.get(cand["id"])
                if rec is None:
                    status, detail = try_paper(cand["id"], cand["version"], fetch, sleep)
                    rec = {**{k: str(cand[k]) for k in FIELDS[:7]}, "status": status, "detail": detail,
                           "date": dt.date.today().isoformat(), "use": "" if status == "latex" else status,
                           "use_detail": ""}
                    rows.append(rec)
                    by_id[rec["id"]] = rec
                    unsaved += 1
                    note(key, rec, status)
                if rec["use"] == "yes":
                    usable[key] += 1
                elif rec["use"] == "":  # LaTeX, not parsed yet
                    pending[pool.submit(parse, safe_name(rec["id"], rec["version"]), min_words)] = (key, rec)
                    queued[key] += 1
            if pending and (not took or len(pending) >= queue_size):
                done, _ = wait(pending, return_when=FIRST_COMPLETED)
                errors = []
                for future in done:
                    key, rec = pending.pop(future)
                    queued[key] -= 1
                    try:
                        rec["use"], rec["use_detail"] = future.result()
                    except BaseException as e:  # e.g. OutsidePathError: stop, after saving the others
                        errors.append(e)
                        continue
                    usable[key] += rec["use"] == "yes"
                    unsaved += 1
                    note(key, rec, f"use {rec['use']} {rec['use_detail']}".rstrip())
                if errors:
                    raise errors[0]
                if unsaved >= flush_every:
                    write_record(record, rows)
                    unsaved = 0
            elif not took and not pending:
                break
    finally:
        write_record(record, rows)
        if own_pool:
            pool.shutdown(cancel_futures=True)
    for key in keys:
        if usable[key] < n:
            print(f"{key}: out of candidates with {usable[key]}/{n} usable", flush=True)
    print(f"done: {sum(usable.values()):,} usable papers in {len(keys):,} field-months", flush=True)


def main() -> None:
    cfg = tomllib.loads(CONFIG.read_text())
    ap = argparse.ArgumentParser(description="Download the first n usable papers per field and month.")
    ap.add_argument("--n", type=int, default=cfg["papers_per_field_month"],
                    help="usable papers per field and month (default: papers_per_field_month)")
    ap.add_argument("--workers", type=int, default=3, help="parser processes")
    args = ap.parse_args()
    pool = ProcessPoolExecutor(args.workers)
    try:
        run(update_candidates(), args.n, RECORD, executor=pool)
    finally:
        pool.shutdown(cancel_futures=True)  # Ctrl-C: don't wait for queued parses; they run again next time


if __name__ == "__main__":
    main()
