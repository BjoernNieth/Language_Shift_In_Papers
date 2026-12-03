# Download until 100 usable papers per field-month

Date: 2026-12-03. Status: proposed.

## Why
A downloaded LaTeX paper is only useful if it parses into prose. Papers whose source is incomplete or unreadable
(missing include files, `\subfile`, a body that only embeds a PDF) and papers with under 1,000 words of plain text
(failed parsing, or short formats such as notes, errata, proceedings abstracts) are excluded. Each excluded paper is
replaced by the next candidate by rank, so every field-month keeps 100 papers. 1,000 words because the Biber features
are rates per 1,000 words, so it is the minimum length of a full paper. The count is the parse's own `prose_words`
(words without the placeholders MATHEXPR, CITEREF, XREF); the Biber tagging is not involved.

## Goals
- `uv run python -m language_shift.download` produces the finished sample: per field-month the first 100 usable
  papers by rank (fewer only where arXiv has no more candidates, early CS months).
- Rerunning the same command is always safe: it continues where it stopped and does only what is missing,
  including papers that were downloaded but whose parse was interrupted.
- The script reads as if it had always worked this way: one walk over the candidates, no separate catch-up phase.
- The committed record `sample/papers.csv` shows for every candidate tried whether it is used and, if not, why.

## Non-goals
- No change to sampling, ranks, versions, the 1-second request pace, or the parse steps themselves.
- No Biber tagging in the download. The tagger's 500-word windows stay as they are.

## Approaches
- **A. Parse as part of the download (picked)**, with the parsing handed to a pool of parser processes through a
  bounded queue, so download and parse run at the same time.
- B. Download and parse separately, in rounds by hand. Rejected: the download alone would not give a finished sample.
- A without the pool (parse one paper at a time in the loop). Rejected: the first run would take about 15 hours for
  the 77,922 papers already downloaded, against about 5 hours with 3 parser processes.

## Design
1. **Usable** = parse status `ok` and `prose_words >= 1000`. The minimum is `min_prose_words = 1000` in
   `config.toml`.
2. **Record:** `sample/papers.csv` gets one new column, `use`, filled for every candidate tried: `yes`, or why it
   is not used. From the download: `pdf_only`, `no_source`, `no_tex`, `error`. From the parse: `short` (detail: the
   word count), `missing_includes`, `subfiles`, `pdf_wrapper`, `not_english` (added later the same day), `no_main`,
   `parse_error`. `status` keeps its
   meaning (what the download found). An empty `use` means: LaTeX downloaded, not parsed yet.
3. **One walk.** Per field-month the candidates are taken in rank order, as today. For each candidate:
   - in the record with a `use` value: taken as recorded;
   - in the record without `use`: its source is on disk; it is queued for parsing (no request to arXiv);
   - not in the record: downloaded and recorded at once (`use` empty if LaTeX, else the download's reason); a
     LaTeX paper is queued for parsing.
4. **When the next candidate of a field-month is taken:** only while `usable + queued < 100` for that field-month.
   Queued papers count as usable until their parse says otherwise; a negative result reopens the field-month and the
   next candidate is taken. Candidates are always taken in rank order and the walk stops for a field-month exactly
   when 100 are usable, so the sample is the same as with one paper at a time, independent of timing.
5. **Parser pool:** 3 worker processes (CPU work; threads would not use several cores), fed through a bounded queue
   (a few papers per worker). The main process walks, downloads (one connection, one request per second) and is
   the only writer of `papers.csv`.
6. **Waiting is not busy:** when no field-month may take a candidate or the queue is full, the main process blocks
   until the next parse result arrives (`concurrent.futures.wait(..., return_when=FIRST_COMPLETED)`); the pause
   between requests is a plain `sleep`. No polling.
7. **Writing the record:** kept in memory, rewritten atomically (temporary file, then rename) every 100 results and
   on exit. An interrupted run loses at most those results; the papers have no `use` and are parsed again next run.
8. **Parse outputs** (prose, comments, TikZ, math, footnotes, the counts row) are written as by `parse` today; an
   unused paper keeps its counts row (with its status) but no output files.
9. **Downstream:** `parse.latex_papers()` and `tag` take the papers with `use = yes` instead of "first n LaTeX
   papers". `parse` on its own stays for re-parsing given ids.
10. A paper that includes a file outside its folder still stops the run (`OutsidePathError`), as now.
11. Docs: research plan (revision 2026-12-03, replacing today's earlier exclusion note), CLAUDE.md (sample and parse
    sections), `config.toml` comment (still says 84).

## Expected first run
About 5 hours: the 77,922 papers already downloaded are parsed by the pool; about 2,500 replacement downloads
(about 3% of papers are excluded or short) run alongside. Later runs only handle what is new.

## Left to the builder
Queue size, test fixtures with a fake fetch and a fake parse, and how the old rows without `use` but with a
non-LaTeX `status` get their `use` (copied from `status`, no parse needed).
