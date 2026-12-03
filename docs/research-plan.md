# Has AI changed how we write papers? Register, TikZ and math in arXiv LaTeX sources

*Research plan · draft 2026-11-17 · target ACL 2027 (ARR, deadline ~early Jan 2027 — check), fallback EMNLP 2027*

## Question
Since ChatGPT (Nov 2022), word choice in scientific writing has shifted measurably ("delve", "intricate"; Liang et al. 2024, Kobak et al. 2024). These studies look only at **words** in **abstracts and introductions**. We ask whether LLMs have also changed **grammar and register**, and **non-prose parts of papers** (TikZ figures, math), and whether these changes track how much each field uses LLMs.

Amro's master project (2026) was a pilot on this question (Biber features + MMD over years, paraphrase test). It showed the question is answerable but could not separate AI influence from ordinary drift. This study is a new design from scratch.

## Hypotheses
- **H1 – Register:** after 2022, the year-to-year shift in Biber features (MMD against a chance baseline) exceeds the pre-2022 drift, and the excess is largest in fields with high LLM use.
- **H2 – TikZ:** the share of papers with TikZ figures (and TikZ figures per paper) rises above the extrapolated 2018–2022 trend, most in high-LLM-use fields. LLMs make TikZ cheap to write.
- **H3 – Paraphrase stability:** LLM rewriting changes recent texts less than older ones, most in high-LLM-use fields (same principle as rewriting-based AI-text detection, Mao et al. 2024, RAIDAR).
- **Exploratory – Math:** LaTeX math style (environments, macros, `\left…\right`, `\operatorname`, macro density). No fixed hypothesis.
- **Bonus – Comments:** LaTeX comments are never published, so leftover prompts or LLM output there is direct evidence. Cheap to scan.

## Design
- **Corpus:** arXiv LaTeX sources, stratified sample of 100 usable papers per field per month (decided 2026-12-03, see the usable rule under Features; 84 LaTeX papers from 2026-11-26; before: 1000 per field-year, raised from 500 on 2026-11-24), 2005-01 to 2026-10 (extended from 2018–2026 on 2026-11-24 for a longer pre-LLM baseline), **latest version** of each paper, dated by that version (decided 2026-11-26; until then v1 only). Dating by the latest version keeps the pre-ChatGPT reference free of post-ChatGPT revisions (2–5% of papers first submitted before Dec 2022 have their latest version after it); the version is pinned to the metadata harvest of 2026-10-30. Consequence to report: recent months mix new papers with revisions of older ones (19% of the papers dated 2026 were first submitted earlier). Downloaded one by one through the arXiv API at the allowed rate (786 field-months × 84 ≈ 66k LaTeX papers ≈ 2–3 days at one request per second; about half were already on disk from the v1 download). A LaTeX paper has a .tex file with `\documentclass` (or `\documentstyle`) and `\begin{document}`; AMS-TeX and plain TeX sources (old math papers) are excluded like PDF-only ones (decided 2026-11-24; report in the data section, it slightly favours early adopters of LaTeX in 2005–2010 math). Papers not in English are excluded from the Biber features (decided 2026-11-27; under 10% English function words or under 60% ASCII words; 49 of the first 14,988 papers, mostly math before 2023; report in the data section; since 2026-12-03 decided by lingua and replaced by the next candidate, see the usable rule). Existing corpora (RedPajama-arXiv, unarXive) stop around 2023 or strip comments and LaTeX.
- **Fields** (by LLM use as in Liang et al. 2024): CS (high), physics (medium), math (low), each the whole arXiv group by primary category (decided 2026-11-24; subfield mix is controlled in the analysis), plus possibly one field with little TikZ so far.
- **Features:**
  - Prose: LaTeX → plain text, the Biber feature set from the EMNLP 2026 paper, fixed-length chunks.
    Parsing decisions (2026-11-19): inline math → placeholder word; `\cite`/`\ref` → placeholder words
    (keeps sentences grammatical for the POS-based features); text after `\appendix` is cut; floats are
    dropped from the prose, their captions go to a separate field (may be combined with prose later).
    Revised 2026-11-23: captions are dropped too (no separate field); the abstract and all main text are
    kept; front matter (title, authors, affiliations, keywords) and headings are dropped; footnotes go
    into the text as a paragraph after the one they belong to. Prose is cut into consecutive windows of
    whole sentences (>400 words, cap 440, as in the EMNLP 2026 paper); a last shorter window is dropped.
    Revised 2026-11-25: windows of whole sentences with at least 500 real words (placeholders not
    counted), cut hard at 550; a last shorter window is dropped; a paper's features are the mean over its
    windows. Placeholders (MATHEXPR, CITEREF, XREF) stay in the text so spaCy parses the sentence (cutting
    math turns "we show that $x$ converges" into a determiner "that" and loses the that-clause, f_21),
    but they count nowhere: pybiber runs with normalize=False; f_16_other_nouns minus the placeholders
    tagged NOUN/PROPN; rates per 1000 tokens with doc_total minus the placeholders; f_43 (TTR) and f_44
    (mean word length) computed without them. Writing math out as text was rejected (many symbol tokens,
    depends on notation style). Measured on 150 papers: MATHEXPR is a median 7.4% of words (max 24%),
    CITEREF 0.7%, XREF 0.9%, so uncorrected they would tie the register features to math density.
    Revised 2026-12-02: footnotes leave the prose (no longer a paragraph after their own) and are kept
    apart (`data/footnotes/<id>.jsonl`, counts `footnotes`, `footnote_words` per paper), to be analysed
    separately if useful; `\footnotetext` counts as a footnote, `\footnotemark` is dropped.
    Revised 2026-12-03 (tagging): no windows; the whole prose of a paper is one document and gives one row
    of features (the windows existed only to be averaged per paper). f_43 is the moving-average type-token
    ratio (MATTR, window of 100 words, pybiber's default; without placeholders), which does not depend on
    paper length as TTR does. Placeholders still count nowhere: their share falls over time (median 9.8% of
    words in 2005–09, 5.8% in 2025–26, on about 77,800 papers), so counting them would bend the trends through
    the placeholder string (word length, nouns, rates), not through the writing. Math and citations are
    features of their own instead: inline math, display math, citations and cross-references per 1,000 real
    words of prose (MATHEXPR in the prose split by the math step's kinds; CITEREF; XREF). Each kind of
    feature is its own source (one table per paper), joined on the paper (`features.combined()`), so further
    taggers can be added.
    Revised 2026-12-03: only *usable* papers are analysed: a complete, readable LaTeX source and at least 1,000
    words of prose (`min_prose_words` in `config.toml`; the Biber features are rates per 1,000 words, so this is
    the minimum length of a full paper). Not usable: `missing_includes` (latexpand could not find an
    `\input`/`\include` file, also when it is only a macro file such as Scientific Word's `tcilatex`), `subfiles`
    (`\subfile` is not expanded), `pdf_wrapper` (the body only embeds a PDF), `short` (under 1,000 words: failed
    parsing or short formats such as notes, errata, proceedings abstracts), `not_english` (lingua, default
    high-accuracy mode, on the first 1,000 words of prose without placeholders, none decided under 100 words; it
    replaces the function-word check of 2026-11-27 and also catches bilingual papers whose prose carries a German
    or Japanese version). The download parses every LaTeX paper
    and replaces an unusable one by the next candidate by rank, so each field-month keeps 100 papers; the population
    is "arXiv papers with a complete LaTeX source and at least 1,000 words of prose". On the 4,716 papers parsed
    first: 54 incomplete or unreadable (1.1%) and 99 short (2.1%, more than half of them math), slightly more in the
    early years; replacing them keeps the counts but not the kind of paper, so the exclusions per field and period
    are reported in the paper (RESULTS.md, 2026-12-03).
  - TikZ: prevalence and count, TikZ vs. `\includegraphics`, code length; second stage: style features (comments, `\tikzset`/`every node/.style`, libraries, coordinate precision).
  - Math: environment and macro counts per 1k tokens.
  - All features (prose, comments, TikZ, math) come from the body, `\begin{document}` to `\appendix`; the appendix is
    never used (2026-11-26). The appendix also starts at a heading titled Appendix without `\appendix`
    (`\section{Appendix}`, `\section*{Appendix A: …}`; 2026-11-30, 15 of 352 papers). Math is counted with floats and front matter (tables, algorithms and titles have math),
    without TikZ; author macros are counted before expansion. Counts are normalised by the prose words.
  - Comments are measured in words and non-empty lines (2026-11-30), not in number of comments: a paragraph
    hidden with `%` on each line is 10 comments, the same paragraph in `\iffalse` or a comment environment is one.
    Each comment keeps its marker (`%`, `\begin{comment}`, `\iffalse`) and its start and end line.
  - Parsing and features use all 100 usable papers per field-month (786 × 100, fewer in early CS months; decided
    2026-12-03). Until then only the first 6 LaTeX papers by rank per field-month were parsed (4,716; decided
    2026-11-26).
- **Analysis:**
  - MMD between consecutive years and against a pre-2022 reference, normalised by a permutation chance distribution, as in the Biber paper.
  - TikZ: interrupted time series (trend 2018–2022 vs. 2023–2026) per field.
  - Dose–response: effect size against field LLM-use estimates.
- **Paraphrase test:** current open models on the cluster rewrite sampled paragraphs; Biber-feature distance between original and rewrite, by year and field.

## Main risks and how to handle them
- **Topic drift:** papers *about* LLMs read differently from papers *written with* LLMs, especially in `cs.CL`. Control by comparing within subfields, or excluding LLM-topic papers by keywords. Math and physics are not affected.
- **Templates and copied TikZ:** Overleaf templates and reused figures shift features without AI. Partly absorbed by the field comparison; deduplicate TikZ blocks across papers.
- **Pre-existing TikZ growth:** handled by the trend extrapolation, not a before/after contrast.
- **Null results:** "words changed, register didn't" is itself a finding. The paper stays reportable.
- **Scope:** prose (H1, H3) is the core result. TikZ (H2) is the second contribution, math and comments are extras that can be dropped.

## Timeline (6 weeks, BMFTR sketch due 30.11 in parallel)
| Week | Work |
|---|---|
| 18–24 Nov | Sampling and download script; download overnight |
| 25 Nov–1 Dec | LaTeX parsing; Biber, TikZ and math features (BMFTR deadline 30.11) |
| 2–8 Dec | MMD with chance baseline; TikZ time series; comment scan |
| 9–15 Dec | Paraphrase test on the cluster; dose–response analysis |
| 16–22 Dec | Writing |
| early Jan | Polish and submit |

## To discuss with Emmanuelle
- Is this the right "safe" paper for ACL, compared with the Biber-guided writing agent (with Jan)?
- Authorship, and how to credit Amro's pilot.
- Fields: add a field with little TikZ? (Physics: all of physics by primary category, decided 2026-11-24.)
- ~~Is ~500 papers per field-year enough?~~ Raised to 1000 per field-year (2026-11-24).

## Key references
- Liang et al. 2024, *Mapping the Increasing Use of LLMs in Scientific Papers* (COLM). Field-level LLM-use estimates; numbers to be checked.
- Kobak et al. 2024, excess vocabulary in PubMed abstracts after ChatGPT.
- Mao et al. 2024, RAIDAR: AI-text detection via rewriting.
- Björn's EMNLP 2026 Biber paper: feature set and MMD method.
- Not yet in Zotero: all three external papers above.
