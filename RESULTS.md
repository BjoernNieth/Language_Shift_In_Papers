# Results

Every result with date, command/commit, n and p-values. Corrections are noted visibly, never silently rewritten.

## 2026-11-26 · Pilot: CS Biber trend, 5 papers per year (no test, not a result to report)
Command: `uv run python -m language_shift.tag <first 5 CS papers by rank per year, 2005–2026>`, then
`uv run python scripts/pilot_cs_trend.py`. n = 110 papers, median 8.5 windows of ≥500 words each; per-paper means.
Purpose: check that tagging runs and the features look sane. No significance test; 5 papers per year is too few.

Mean 2005–2022 → 2023–2026, difference in pre-period SDs: mean word length 5.01 → 5.59 (+2.2), TTR 0.42 → 0.50 (+1.5),
nominalizations 36.7 → 50.2 (+1.1), other nouns 260 → 296 (+1.0), attributive adjectives 67 → 78 (+0.8),
prepositions 134 → 114 (−1.3), agentless passives 15.8 → 11.4 (−0.8), present tense 71 → 65 (−0.6).
Word length, TTR and nouns already rose 2005–2022 (word length 4.87 → 5.27), so before/after overstates any
AI effect; the trend has to be extrapolated, as planned.

## 2026-11-27 · Preliminary: Biber, TikZ and comments by quarter, new sample (plots only, no test)
New sample (per field-month, latest version, dated by it; 2026-11-26). Download in progress: the first ~19 LaTeX
papers per field-month, 15,073 parsed (`uv run python -m language_shift.parse --per-field-month 22`), Biber-tagged on
Alex (jobs 5086120, 5086805; uncommitted code); 14,941 papers with features after skipping non-English papers and
papers under one window. Plots (scratch, not in the repo, as asked): `data/plots/biber_by_quarter/`,
`data/plots/tikz_comments_by_year/`. About 60 papers per field-quarter; 2026 Q4 is October only (about 20).
Seen by eye, not tested: present participles (f_25) jump in all three fields from 2023; CS also shows rises in
nominalizations, gerunds, attributive adjectives, TTR and word length and a fall in prepositions, passives and
modals, partly on top of pre-trends. Math TikZ share keeps rising (no clear break); CS comments per paper fall
after 2022.

## 2026-12-03 · Parse exclusions: incomplete or unreadable LaTeX sources
Command: `uv run python -m language_shift.parse` (first 6 LaTeX papers by rank per field-month), uncommitted code on
12f4159 (footnotes out of the prose, `\include{x.tex}` fix, exclusion statuses). n = 4,716 papers.
Excluded: 40 `missing_includes` (an `\input`/`\include` file not in the upload; about 25 of them only macro files such
as `tcilatex`, `psfig`, the rest sections, tables or the authors' definitions), 12 `pdf_wrapper`, 2 `subfiles`;
9 more have under 500 prose words (8 short notes, errata, proceedings abstracts; 1 figures only). Usable: 4,653.

| Field   | 2005–09 | 2010–14 | 2015–19 | 2020–24 | 2025–26 |
|---------|---------|---------|---------|---------|---------|
| CS      | 3 / 360 | 2 / 360 | 13 / 360 | 5 / 360 | 0 / 132 |
| Math    | 13 / 360 | 5 / 360 | 8 / 360 | 0 / 360 | 1 / 132 |
| Physics | 5 / 360 | 3 / 360 | 4 / 360 | 1 / 360 | 0 / 132 |

Cells: papers excluded or under 500 words / papers sampled. At most 3.6% of a cell (math 2005–09, CS 2015–19, the
latter mostly PDF wrappers); `\subfile` occurs in 67 of all 77,922 LaTeX papers of the sample (0.09%).

## 2026-12-03 · Language check with lingua on the parsed papers
Command: `language.detect_language` (lingua-language-detector 2.2.0, all languages, default high-accuracy mode, first
1,000 words of prose without placeholders) on all 4,667 files in `data/prose/`; uncommitted code on 12f4159.
English: 4,652; not English: 14 (German 3, French 3, Turkish 3, Russian 2, Latin, Polish, Japanese 1 each); no
decision: 1 (under 100 words). Against the function-word check of 2026-11-27 (re-implemented approximately): it
agrees on 10, lingua alone flags 4: three bilingual papers whose prose carries a German synopsis or a Japanese
translation (0902.2228v1, 1507.00299v1, 2303.05674v2) and a German thesis with an English title (1108.0311v1);
the old check flags none that lingua calls English. lingua's low-accuracy mode is unusable here: it called 924
papers (20%) Dutch, Portuguese, Esperanto, ... with confidence 1.0, English texts it gets right up to 200 words.
