"""All features of the sample in one table: each source gives one row per paper, combined() joins them.

    from language_shift.features import combined
    df = combined()   # one row per paper of the sample: field, year, month, rank, subfield, paper, features

Sources (decided 2026-12-03: one module per kind of feature, joined on the paper; a new tagger is one more entry
in SOURCES):
    biber   tag.py: n_words and the 67 Biber features of the whole paper (data/features/biber/)
    prose   the parse's counts of the prose (data/features/papers/<id>.json) per 1,000 prose words:
            inline_math, display_math, cite, ref (MATHEXPR split by the math step's kinds; CITEREF; XREF)
A paper of the sample missing from a source, or a column in two sources, is an error: no half-finished source
and no silent overwrite.
"""

from __future__ import annotations

import json

import polars as pl

from language_shift import tag
from language_shift.parse import ROWS_DIR, sample_papers

PROSE_RATES = {"inline_math": "prose_math_inline", "display_math": "prose_math_display", "cite": "prose_cites",
               "ref": "prose_refs"}  # feature: count in the parse's row


def prose_rates(papers: list[str]) -> pl.DataFrame:
    """Math and citations per 1,000 prose words. A counts row from before 2026-12-03 lacks the counts: KeyError
    (parse the paper again)."""
    rows = []
    for paper in papers:
        r = json.loads((ROWS_DIR / f"{paper}.json").read_text(encoding="utf-8"))
        rows.append({"paper": paper, **{k: r[c] * 1000 / r["prose_words"] for k, c in PROSE_RATES.items()}})
    return pl.DataFrame(rows, schema={"paper": pl.String, **{k: pl.Float64 for k in PROSE_RATES}})


def biber(papers: list[str]) -> pl.DataFrame:
    return tag.paper_features().filter(pl.col("paper").is_in(papers))


SOURCES = {"biber": biber, "prose": prose_rates}


def combined() -> pl.DataFrame:
    sample = sample_papers().rename({"dir": "paper"})
    papers = sample["paper"].to_list()
    out = sample
    for name, source in SOURCES.items():
        df = source(papers)
        if missing := len(set(papers) - set(df["paper"])):
            raise ValueError(f"{name}: {missing:,} of {len(papers):,} papers missing")
        if clash := (set(df.columns) - {"paper"}) & set(out.columns):
            raise ValueError(f"{name}: columns already there: {sorted(clash)}")
        out = out.join(df, on="paper", how="left")
    return out
