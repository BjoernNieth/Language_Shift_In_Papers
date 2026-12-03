# Language Shift in Papers

Has AI changed how papers are written? We test whether LLMs changed **register** (Biber features), **TikZ** use and
**math style** in arXiv LaTeX sources (2005–2026), beyond the word-level shifts already reported (Liang et al. 2024,
Kobak et al. 2024), and whether the change tracks each field's LLM use.

- **Target:** ACL 2027 via ARR (deadline early Jan 2027, check the exact date). Fallback: EMNLP 2027.
- **Plan:** `docs/research-plan.md` is the source of truth for hypotheses (H1 register, H2 TikZ, H3 paraphrase
  stability, exploratory math, comment scan), design, risks and the six-week timeline. Update it when the design
  changes. Don't let code and plan drift apart.
- **People:** Björn (first author), supervised by Emmanuelle. Amro's master project was the pilot. Credit it in the
  paper; this repo is a new design from scratch, not his code.
- **Second Brain:** project *Linguistics*. Background in `~/Documents/Second_Brain/wiki/ideas.md` and
  `wiki/publications/biber-register-aware-evaluation.md` (the EMNLP 2026 paper whose feature set and MMD method we
  reuse). Sessions are summarized into the vault's daily log, so state report-worthy outcomes clearly.

## Pipeline (planned)
`sample → download → parse → features → analysis`, one script per stage. Each stage reads the previous stage's
output from disk, is resumable, and skips work already done.

1. **Sample:** stratified 100 usable papers per field per **month** (since 2026-12-03; 84 LaTeX papers from 2026-11-26;
   before: 1000 per field-year),
   2005-01 to 2026-10, fields CS, physics, math (each the whole arXiv group). A paper is **dated by its latest
   version** (the one downloaded), so a 2019 paper revised in 2024 counts as 2024-xx (decided 2026-11-26; 19%
   of the papers dated 2026 were first submitted earlier).
   Seed, first and last date, fields and papers per field-month are in `config.toml`; `uv run python -m language_shift.sample`
   ranks every paper of the fields and months in `data/sample/candidates.csv` (with the version to fetch; not committed; drawn fresh at every download start). A paper's rank depends only on
   the seed and its own field-month, so ranks
   never change: the download takes candidates in rank order until n *usable* papers per field-month, so raising n
   keeps the first n. Every prefix has the subfields (primary categories) in that month's proportions. Early CS
   months have fewer papers than that (some under 100 candidates). The
   download's record of the candidates it tried is `sample/papers.csv` (committed): `status` (what the download
   found), `use` (`yes`, or why not: `pdf_only`, `no_source`, `no_tex`, `error`, `short`, `missing_includes`,
   `subfiles`, `pdf_wrapper`, `no_main`, `parse_error`; empty = LaTeX not parsed yet) and `use_detail`.
   **Usable** (2026-12-03) = complete, readable LaTeX source and at least `min_prose_words` = 1,000 words of prose
   (`config.toml`); any other paper is replaced by the next candidate by rank.
2. **Download:** LaTeX source of the **latest version** (since 2026-11-26, before v1 only), pinned to the number
   of versions in the metadata harvest of 2026-10-30, so the sample is reproducible. Folders are `<id>v<n>`; sources
   already on disk are not fetched again (a paper with one version reuses the old v1 download). The v1-by-year
   record of the first download is kept in `data/sample/papers_v1_by_year_2026-11-26.csv`. From `export.arxiv.org`, one
   request per second (arXiv's bulk-data guidance; OAI-PMH metadata keeps the API's 3 seconds), a single
   connection, a descriptive User-Agent without personal data. `uv run python -m language_shift.download` downloads,
   unpacks (a LaTeX paper = a .tex file with `\documentclass` and `\begin{document}`, so AMS-TeX and plain TeX
   are excluded, since 2026-11-24) and parses each LaTeX paper in a pool of 3 worker processes (`--workers`) while
   it goes on downloading. One walk over the candidates in rank order until n usable papers per field-month: a
   recorded decision is reused, a downloaded but unparsed paper is parsed without a request to arXiv, anything
   else is downloaded; a field-month takes its next candidate only while usable + queued < n. Rerunning is always
   safe; the record is written atomically every 100 results and on exit. Temporary errors retry the same paper with growing
   pauses (15 s up to 10 min, 8 tries, then the run stops; a download that keeps breaking off
   midway is recorded as `error` instead and the run goes on); PDF-only, missing sources and unparsable archives move on to the next candidate.
3. **Parse:** LaTeX → plain prose (drop math, citations, floats); extract TikZ blocks, math environments and
   `%` comments separately. Keep the parser deterministic and test it on a handful of real sources.
   Steps are listed in `src/language_shift/pipeline.py` (`STEPS`); `uv run python -m language_shift.pipeline <id>v1`
   prints a per-step trace, writes every intermediate text to `data/trace/<id>/`; `--step <name>` runs one step and `--from <name>` that step and all later ones, each on the saved text of the step before (so hand edits count); `--list` names the steps; in code `run_step`, `run_from`, `load_step`.
   The download parses (`parse.parse_for_sample`): prose (`data/prose/<id>.txt`, without footnotes since 2026-12-02), comments, TikZ blocks, math and footnotes (`data/footnotes/`) per paper, and one row of counts per paper
   (body only: `\begin{document}` to `\appendix`; the appendix is never used). A missing `\input`/`\include` file,
   `\subfile` or a body that only embeds a PDF gives the status `missing_includes`, `subfiles` or `pdf_wrapper`; the
   last step (`language`, lingua on the first 1,000 words; none decided under 100) gives `not_english`; an
   unused paper keeps its counts row but no output files. `uv run python -m language_shift.parse` writes
   `data/features/papers.parquet` for the sample (`parse.sample_papers()`, `use = yes`); with ids it re-parses
   those papers. `tag` takes `sample_papers()`.
   `uv run python -m language_shift.tag` turns that into one row per paper (whole paper, no windows since
   2026-12-03): `n_words` and the 67 Biber features (placeholders counted nowhere; `f_43` = MATTR over 100 words)
   in `data/features/biber/<id>.parquet` (4 CPU threads by default; on Alex `scripts/tag.slurm`). pybiber 0.3.1
   needs `polars<2`. Feature sources are separate modules joined on the paper by `features.combined()`
   (`biber`; `prose`: `inline_math`, `display_math`, `cite`, `ref` per 1,000 prose words from the counts rows);
   a new tagger is one more entry in `features.SOURCES`.
4. **Features:** Biber features per paper, TikZ prevalence/counts/style, math macro and
   environment counts per 1k tokens. Biber code from the EMNLP 2026 paper:
   `github.com/BjoernNieth/Register_Aware_LLMs` (`scripts/02_get_biber_features.py`, `scripts/01_prepare_data.py`
   for the windows; here whole papers, see the research plan, 2026-12-03). It used `pybiber==0.2.0` + spaCy `en_core_web_trf`, re-creating `CorpusProcessor`
   per batch to avoid an inflated `f_23_wh_clause`. This study uses the newest pybiber (0.3.1+); numbers need
   not match the EMNLP paper (0.3.1 changed `f_13` and the default of `f_19`). Keep the `f_23` sanity check.
5. **Analysis:** MMD between years and against the pre-2022 reference, normalised by a permutation chance
   distribution; interrupted time series for TikZ; dose–response against field LLM use; paraphrase test.

## Data
- Raw sources, parsed text and feature tables live in `data/` (gitignored). Never commit downloaded papers.
- Commit code, the ID lists, small result tables and figures.

## Running
- Python with `uv` (`uv run python …`), dependencies in `pyproject.toml`, as in Björn's other repos.
- Flattening calls `latexpand` from TeX Live (tested with v1.7.2); it must be on the PATH.
- Sampling, download and parsing run on the Mac. The paraphrase test (open LLMs rewriting paragraphs) runs on the
  NHR@FAU clusters: use the `/hpc` skill (needs a `.hpc.toml` in this repo).

## Results and claims
- Record every result in `RESULTS.md` with date, command/commit, n and p-values. Correct earlier entries visibly
  (note the correction), don't silently rewrite them.
- Every figure and table is produced by a script in the repo.
- Guard against the known confounds before claiming an AI effect: topic drift (papers *about* LLMs, esp. `cs.CL`),
  templates and copied TikZ (deduplicate), pre-existing trends (compare against the 2018–2022 trend, not just
  before/after). Null results are reportable findings; say so rather than hunting for significance.
