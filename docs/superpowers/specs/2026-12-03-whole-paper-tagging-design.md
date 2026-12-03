# Biber features per whole paper, MATTR, and math and citation rates

Date: 2026-12-03. Status: approved by Björn (conversation of 2026-12-03).

## Why
Björn wants one value per paper, not per 500-word window; the windows existed only to be averaged. Tagging the whole
paper is simpler. The type-token ratio is the one feature that depends on text length, so it becomes the moving-average
type-token ratio (MATTR, window of 100 words, pybiber's default with `force_ttr=False`), which does not. Math and
citations are features of their own (Björn wanted them as features anyway).

## Goals
- `tag` writes one row per paper: `paper`, `n_words` (real words), the 67 Biber features, and four rates per 1,000
  real words: `inline_math`, `display_math`, `cite`, `ref`.
- The placeholders MATHEXPR, CITEREF, XREF stay in the text for parsing and count nowhere in the Biber features (as
  now): not in the word total of the rates, not in `f_16_other_nouns`, not in `f_43` or `f_44`. Reason (discussed):
  their effect depends on the placeholder string, not on the paper, and their share falls over time (median 9.8% of
  words in 2005–09, 5.8% in 2025–26), so leaving them in would bend trends. What math does to the sentence around it
  stays in the features.

## Non-goals
- No change to the parse steps or the prose. No change to the download, apart from the counts row it writes.

## Approaches
- **Whole paper + MATTR (picked).**
- Whole paper + TTR on the first 1,000 words. Not picked: MATTR uses the whole text and is pybiber's default.
- Keep windows. Not picked: Björn is not interested in windows.

## Design
1. **Parse** adds four counts of the prose (`data/prose/<id>.txt`) to the counts row:
   `prose_math_display` (display formulas cut by the `math` step), `prose_math_inline` (MATHEXPR in the prose minus
   the display ones), `prose_cites` (CITEREF in the prose), `prose_refs` (XREF in the prose). Display math in
   footnotes, which leave the prose after the math step, is rare; the small error goes to the inline count.
2. **Tag**: the whole prose is one document for `en_core_web_trf` (no sentence splitter, no windows). pybiber counts
   with `normalize=False`; rates are per 1,000 real words (non-punctuation tokens without placeholders). `f_43` is
   MATTR without placeholders: lowercase alphabetic tokens, `token_tag` pairs, mean of the type-token ratio of every
   100 consecutive ones (as pybiber computes it). The four new rates are the parse counts × 1000 / real words.
   The `f_23_wh_clause >= 1000` check stays.
3. `paper_means()` becomes `paper_features()`: all rows of `data/features/biber/`.
4. The window files already in `data/features/biber/` move to `data_depricated/biber_windows/`.
5. Docs: research plan revision 2026-12-03, CLAUDE.md, tag.py and parse.py docstrings.

## Left to the builder
Names of helpers; the test texts.
