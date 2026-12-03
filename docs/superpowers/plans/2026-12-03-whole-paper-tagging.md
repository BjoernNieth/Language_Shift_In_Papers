# Whole-paper tagging Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Biber features per whole paper with MATTR, plus inline math, display math, citation and reference rates.

**Architecture:** parse adds four prose counts to the per-paper counts row (`data/features/papers/<id>.json`);
tag tags the whole prose as one document, recomputes MATTR without placeholders and divides the four counts by
the real-word total.

**Tech Stack:** Python, spaCy (`en_core_web_trf`), pybiber 0.3.1, polars, pytest.

**Spec:** `docs/superpowers/specs/2026-12-03-whole-paper-tagging-design.md`

## Global Constraints
- Placeholders MATHEXPR, CITEREF, XREF count nowhere in the Biber features.
- MATTR window = 100 (pybiber default), over lowercase `^[a-z]+$` tokens as `token_tag` pairs.
- Rates per 1,000 real words (non-punctuation tokens minus placeholders).

## Review Focus
- A paper with no display math or no citations: rates are 0, not null.
- A paper whose counts row lacks the new columns (parsed before this change): tag must fail loudly, not write 0.
- `f_23_wh_clause >= 1000` still stops the run.
- MATTR on a document with fewer than 100 alphabetic tokens: null, not a crash (not expected for usable papers).
- Old window parquet files must not be mixed into `paper_features()`.

---

### Task 1: Prose counts in the parse row

**Files:** Modify `src/language_shift/parse.py` (row and docstring); Test `tests/test_parse.py`

- [ ] Test `test_prose_counts_of_math_citations_and_refs`: a paper with 2 inline formulas, 1 display formula and
  1 inline formula in a figure caption, 2 `\cite`, 1 `\ref` in the prose and a footnote with `$x$` gives
  `prose_math_inline == 2`, `prose_math_display == 1`, `prose_cites == 2`, `prose_refs == 1`.
- [ ] Run, expect KeyError. Implement: display = math step's removed with kind display; inline = MATHEXPR words in
  the prose − display; cites/refs = CITEREF/XREF words in the prose. Run, expect PASS; full suite green.

### Task 2: Whole-paper tagging with MATTR and the four rates

**Files:** Modify `src/language_shift/tag.py`, `tests/test_tag.py`

**Interfaces:** `biber_without_placeholders(tokens) -> pl.DataFrame` (f_43 now MATTR);
`tag_paper(paper, text, tagger, counts: dict) -> pl.DataFrame` (one row: paper, n_words, 67 features, inline_math,
display_math, cite, ref); `paper_features() -> pl.DataFrame`.

- [ ] Tests: `test_without_placeholders_it_equals_pybiber` compares with `pb.biber(toks)` (MATTR; text > 200
  alphabetic tokens); `test_placeholders_count_nowhere` checks f_43 against a MATTR computed by hand without
  placeholders; `test_a_paper_is_one_row_with_math_and_citation_rates` (counts {2,1,2,1} on a text with known
  real words → rates); `test_counts_from_before_the_change_fail` (row without `prose_cites` → KeyError);
  window tests removed.
- [ ] Run, expect failures. Implement; drop `windows`, `_capped`, the splitter; main reads the counts row.
- [ ] Run tag tests and full suite, expect PASS.

### Task 3: Docs and old files
- [ ] Research plan revision 2026-12-03, CLAUDE.md, tag.py docstring; move `data/features/biber/*.parquet` to
  `data_depricated/biber_windows/`.
