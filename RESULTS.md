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
