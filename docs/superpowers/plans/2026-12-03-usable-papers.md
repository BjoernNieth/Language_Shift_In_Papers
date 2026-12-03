# Download Until 100 Usable Papers Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `uv run python -m language_shift.download` walks the ranked candidates and ends with the first 100 *usable*
papers per field-month (parsed, complete source, ≥1,000 prose words), parsing in a process pool while it downloads;
rerunning it always continues where it stopped.

**Architecture:** `sample/papers.csv` gets a `use` column (and `use_detail`), read and written atomically by a new
`record.py`. `parse.py` gains a picklable worker `parse_for_sample` that parses one paper and returns its `use`.
`download.run` becomes one walk: per field-month in rank order it takes recorded decisions as they are, queues
downloaded-but-unparsed papers, downloads new ones, and hands parsing to an injected executor; it takes the next
candidate of a field-month only while `usable + queued < n`, and blocks on `concurrent.futures.wait(FIRST_COMPLETED)`
when it cannot proceed.

**Tech Stack:** Python 3 (uv), polars, `concurrent.futures`, pytest.

**Spec:** `docs/superpowers/specs/2026-12-03-usable-papers-design.md`

## Global Constraints

- Usable = parse status `ok` and `prose_words >= 1000`; the value comes from `min_prose_words = 1000` in `config.toml`.
- `use` values: `yes`; download reasons `pdf_only`, `no_source`, `no_tex`, `error`; parse reasons `short`,
  `missing_includes`, `subfiles`, `pdf_wrapper`, `no_main`, `parse_error`. Empty `use` = LaTeX downloaded, not parsed.
- `status` and `detail` keep their current meaning (what the download found). The parse's detail goes into a new
  column `use_detail` (word count for `short`, the error message for `parse_error`) so the download's `detail`
  (main files) is not overwritten. *(Builder's call: the spec put the word count in "detail"; a separate column
  keeps both.)*
- Column order: `field, year, month, rank, id, version, subfield, status, detail, date, use, use_detail`.
- One connection to arXiv, pacing unchanged (`arxiv_source._get`); 3 parser processes by default.
- `papers.csv` is rewritten atomically (temp file in the same folder, `os.replace`) every 100 parse results and on
  exit, including on Ctrl-C and on errors.
- `OutsidePathError` from a worker stops the run (after the record is written).
- No git commits: Björn commits himself (global rule). Each task ends with the full test suite passing instead.

## Review Focus

1. **Ctrl-C while parses are queued:** finished results are in `papers.csv`, unfinished papers keep an empty `use`,
   and a rerun ends with the same record as an uninterrupted run — test in Task 3.
2. **The existing 77,922-row record without `use` columns:** no arXiv request for any recorded paper; non-LaTeX rows
   get `use = status` without parsing; LaTeX rows are parsed — tests in Tasks 1 and 3.
3. **A field-month whose candidates run out while parses are still pending:** it must not be declared finished
   before its last results arrive; a negative result with no candidates left ends it below n with a message —
   test in Task 3.
4. **A worker that raises (`OutsidePathError`):** the run stops, but results already finished are written first —
   test in Task 3.
5. **Raising n later (100 → 120):** recorded decisions are reused; only the extra papers are fetched or parsed —
   test in Task 3.

---

### Task 1: The record with `use` (read, fill, atomic write)

**Files:**
- Create: `src/language_shift/record.py`
- Modify: `src/language_shift/download.py` (remove `FIELDS`, `read_record`; import them from `record.py`)
- Test: `tests/test_record.py`

**Interfaces:**
- Produces:
  - `FIELDS: list[str]` — the column order above.
  - `DOWNLOAD_REASONS = {"pdf_only", "no_source", "no_tex", "error"}`
  - `read_record(path: Path) -> list[dict]` — every row has all `FIELDS`; a missing `use`/`use_detail` becomes `""`;
    a row with `use == ""` and `status in DOWNLOAD_REASONS` gets `use = status`. Missing file → `[]`.
  - `write_record(path: Path, rows: list[dict]) -> None` — header + rows in `FIELDS` order, via a temp file in
    `path.parent` and `os.replace`; creates `path.parent`.

- [ ] **Step 1: Write the failing tests** in `tests/test_record.py`:
  - `test_an_old_record_gets_use_from_the_download_status`: write a CSV with the old 10 columns and rows with status
    `latex`, `pdf_only`, `no_source`, `no_tex`, `error`; `read_record` gives `use` `""`, `pdf_only`, `no_source`,
    `no_tex`, `error` and `use_detail == ""` for all.
  - `test_write_then_read_round_trips`: rows with `use` `yes` and `short`/`use_detail` `"742"` come back equal.
  - `test_write_leaves_no_temp_file_and_keeps_the_old_file_if_writing_fails`: after a normal write the folder holds
    only `papers.csv`; with `csv.DictWriter.writerow` monkeypatched to raise on the second row, `write_record`
    raises and `papers.csv` still has its previous content and no temp file is left.
- [ ] **Step 2: Run** `uv run pytest tests/test_record.py -v` — expected: FAIL (module missing).
- [ ] **Step 3: Implement** `record.py` (temp file via `tempfile.NamedTemporaryFile(dir=path.parent, delete=False)`,
  removed in a `finally` if `os.replace` did not happen) and switch `download.py` to import from it.
- [ ] **Step 4: Run** `uv run pytest -q` — expected: all pass.

### Task 2: Parsing for the sample (`use` of one paper), config, selection

**Files:**
- Modify: `config.toml` (add `min_prose_words = 1000`; fix the comment "12 x 84" → "12 x 100 = 1,200 a year",
  and say the download counts *usable* papers)
- Modify: `src/language_shift/parse.py`
- Modify: `src/language_shift/tag.py:134-143`
- Test: `tests/test_parse.py`

**Interfaces:**
- Consumes: `record.read_record` (Task 1).
- Produces:
  - `parse.usability(row: dict, min_words: int) -> tuple[str, str]` — from a counts row: `ok` with
    `prose_words >= min_words` → `("yes", "")`; `ok` below → `("short", str(prose_words))`; `missing_includes`,
    `subfiles`, `pdf_wrapper`, `no_main` → `(status, "")`; `error: …` → `("parse_error", message)`.
  - `parse.parse_for_sample(dir_name: str, min_words: int) -> tuple[str, str]` — top-level (picklable): parses
    `DATA_DIR / "unpacked" / dir_name` with `parse_paper`, returns `usability(...)`; for anything but `yes` calls
    `_remove_outputs(dir_name)` (the counts row stays). Lets `OutsidePathError` through.
  - `parse.sample_papers() -> pl.DataFrame` — rows of `sample/papers.csv` with `use == "yes"`: columns `field, year,
    month, subfield, dir`, sorted by field, year, month, rank (same shape as `latex_papers`).
  - `parse.MIN_PROSE_WORDS: int` — read from `config.toml`.
- `parse.main()` without ids: writes the table for `sample_papers()` (no parsing; `--per-field-month` removed);
  with ids: re-parses those papers as now. `latex_papers` stays (used by `scripts/pilot_cs_trend.py`).
- `tag.main()` takes `sample_papers()["dir"]` instead of `latex_papers()` (keep the `is_ok` check).

- [ ] **Step 1: Write the failing tests** in `tests/test_parse.py`:
  - `test_usability` (parametrized): `{"status": "ok", "prose_words": 1000}` → `("yes", "")`;
    `{"status": "ok", "prose_words": 999}` → `("short", "999")`; `{"status": "pdf_wrapper"}` → `("pdf_wrapper", "")`;
    `{"status": "error: X: y"}` → `("parse_error", "error: X: y")`; all with `min_words=1000`.
  - `test_a_short_paper_keeps_its_row_but_no_prose`: the `PAPER` fixture (8 prose words) via `parse_for_sample`
    with `min_words=1000` → `("short", "8")`; its counts row exists, `PROSE_DIR/<id>.txt` does not. With
    `min_words=5` → `("yes", "")` and the prose file exists. (Monkeypatch `parse.DATA_DIR` so
    `DATA_DIR / "unpacked" / name` is the fixture paper.)
  - Replace `test_the_sample_is_the_first_n_latex_papers_per_field_month` by
    `test_the_sample_is_the_papers_in_use`: a `papers.csv` with `use` `yes`, `short`, `yes`, `""` → only the two
    `yes` rows, in rank order, `dir` built with `safe_name`.
- [ ] **Step 2: Run** `uv run pytest tests/test_parse.py -v` — expected: the new tests FAIL.
- [ ] **Step 3: Implement** the interfaces above, the config value and the `tag.py` change.
- [ ] **Step 4: Run** `uv run pytest -q` — expected: all pass.

### Task 3: The download walk with a parser pool

**Files:**
- Modify: `src/language_shift/download.py` (`run`, `main`, module docstring)
- Test: `tests/test_download.py`

**Interfaces:**
- Consumes: `record.FIELDS`, `read_record`, `write_record` (Task 1); `parse.parse_for_sample`, `MIN_PROSE_WORDS`
  (Task 2); `arxiv_source.safe_name`.
- Produces: `run(candidates: pl.DataFrame, n: int, record: Path, fetch: Callable = fetch_paper,
  sleep: Callable = time.sleep, parse: Callable[[str, int], tuple[str, str]] = parse_for_sample,
  executor: Executor | None = None, min_words: int = MIN_PROSE_WORDS, queue_size: int = 12,
  flush_every: int = 100) -> None`. `executor=None` → `ProcessPoolExecutor(3)` created and shut down by `run`.
  `main()` gains `--workers` (default 3).

The walk (the part the signature and tests do not determine):

```
rows = read_record(record); by_id = {r["id"]: r for r in rows}
per field-month key: candidate iterator in rank order (all candidates, recorded or not),
                     usable[key] = number of its recorded rows with use == "yes", queued[key] = 0
pending: dict[Future, row]
try:
    while True:
        took = False
        for key in field-months in sorted order (fields take turns, as today):
            if key exhausted or usable[key] + queued[key] >= n or len(pending) >= queue_size: continue
            row = next candidate of key; None → mark exhausted, continue
            took = True
            rec = by_id.get(row["id"])
            if rec is None: status, detail = try_paper(...); rec = new row (use = "" if status == "latex"
                            else status); append to rows and by_id; write_record (a download is recorded at once)
            if rec["use"] == "yes": usable[key] += 1
            elif rec["use"] == "" (LaTeX, not parsed): submit parse(safe_name(id, version), min_words); queued[key] += 1
        if pending and (not took or len(pending) >= queue_size):
            done, _ = wait(pending, return_when=FIRST_COMPLETED)
            for each future: rec = pending.pop(f); use, use_detail = f.result(); store; queued -= 1; usable += use == "yes"
            write_record every flush_every results
        elif not took and not pending: break
finally:
    write_record(record, rows)   # also on Ctrl-C and worker errors
report field-months that ended below n (out of candidates)
```

Keep `try_paper`, the progress print (now `(usable/n, queued q)`), and the fields-take-turns order.

- [ ] **Step 1: Adapt the existing tests and write the new ones** in `tests/test_download.py`. A fake parse at
  module level: `fake_parse(dir_name, min_words)` returns `("short", "700")` for ids starting with `s`,
  `("missing_includes", "")` for ids starting with `m`, else `("yes", "")`; tests pass
  `executor=ThreadPoolExecutor(2)` and `parse=fake_parse`. Change `record()` to return `(id, status, use)`.
  - Existing tests keep their meaning with `use`: rank order until n usable; fields take turns; restart repeats
    nothing; raising n keeps the first papers (Review Focus 5: second run with n=3 after n=2 makes no `fetch` call
    for recorded ids and no `parse` call for rows already decided).
  - `test_unusable_papers_are_replaced_by_the_next_candidates`: candidates `a1, s2, m3, a4, a5` with n=3 →
    record `a1 yes, s2 short (use_detail 700), m3 missing_includes, a4 yes, a5 yes`, nothing beyond.
  - `test_a_recorded_latex_paper_without_use_is_parsed_not_fetched` (Review Focus 2): an old-format record with
    `a1 latex`, `pdf2 pdf_only` → run makes no `fetch` call for them, `parse` is called for `a1` only, `pdf2` gets
    `use = pdf_only`.
  - `test_a_full_queue_is_not_overtaken`: with a parse that blocks on a `threading.Event` until released and
    `queue_size=2`, the walk never has more than 2 parses pending and fetches no candidate of a field-month whose
    `usable + queued` is already n (n=2: after `a1, a3` are queued, `a5` is not fetched until a result says short).
  - `test_ctrl_c_keeps_finished_results_and_a_rerun_matches` (Review Focus 1): fetch raises `KeyboardInterrupt` on
    its 4th call → `papers.csv` exists, finished parses have `use`, the rest `""`; a second run ends with the same
    `(id, status, use)` list as an uninterrupted run on a fresh path.
  - `test_running_out_of_candidates_waits_for_pending_results` (Review Focus 3): field-month with candidates
    `a1, s2` and n=2 → ends with `a1 yes, s2 short`, prints an out-of-candidates line naming 1/2.
  - `test_a_worker_error_stops_the_run_after_writing_the_record` (Review Focus 4): parse raises `OutsidePathError`
    for id `x3` → `run` raises `OutsidePathError`; `papers.csv` holds `a1` with `use = yes`.
- [ ] **Step 2: Run** `uv run pytest tests/test_download.py -v` — expected: new tests FAIL.
- [ ] **Step 3: Implement** `run` as above and `main` (`ProcessPoolExecutor(args.workers)`).
- [ ] **Step 4: Run** `uv run pytest -q` — expected: all pass.
- [ ] **Step 5: Smoke test on real data without network:** copy `sample/papers.csv` to the scratchpad, keep only
  the rows of one field-month (e.g. math 2005-01) with `status == latex`, run
  `run(candidates_of_that_month, 3, <copy>, fetch=<raises if called>)` with the real `parse_for_sample` →
  expected: 3 rows with `use = yes` (or replacements recorded), no fetch call.

### Task 4: Docs

**Files:**
- Modify: `CLAUDE.md` (Pipeline: Sample/Download — target is 100 *usable* papers per field-month, `use` column,
  parse runs inside the download with 3 workers; Parse — `parse` without ids only writes the table, with ids
  re-parses; remove "first 6 LaTeX papers … 4,716")
- Modify: `docs/research-plan.md` (revision 2026-12-03: replace today's earlier exclusion note by the usable rule:
  excluded statuses and `< 1000` prose words are replaced by the next candidate by rank; the population is
  "papers with a complete LaTeX source and at least 1,000 words of prose")
- Modify: `src/language_shift/download.py` and `src/language_shift/parse.py` module docstrings to match.

- [ ] **Step 1: Edit the three places** so code and plan agree (CLAUDE.md rule: "Don't let code and plan drift").
- [ ] **Step 2: Run** `uv run pytest -q` — expected: all pass; `grep -n "84\|4,716\|first 6" CLAUDE.md config.toml
  docs/research-plan.md` shows no stale sample size.
