"""Rough CS trend of a few Biber features (pilot, 2026-11-26). Needs the tagged papers in data/features/biber/:
    uv run python -m language_shift.tag <the first 5 CS papers by rank of each year>
    uv run python scripts/pilot_cs_trend.py
The numbers in RESULTS.md (2026-11-26) are from 500-word windows and TTR (code of commit 12f4159); since
2026-12-03 tag.py tags whole papers with MATTR, so a rerun gives other numbers.
"""
import polars as pl
from language_shift.tag import paper_features
from language_shift.parse import latex_papers
m = paper_features().join(latex_papers(76).select("dir", "field", "year"), left_on="paper", right_on="dir")
m = m.filter(pl.col("field") == "cs")
feats = {"f_01_past_tense": "past", "f_03_present_tense": "present", "f_06_first_person_pronouns": "1st pers",
         "f_14_nominalizations": "nominal", "f_16_other_nouns": "nouns", "f_17_agentless_passives": "passive",
         "f_39_prepositions": "prep", "f_40_adj_attr": "attr adj", "f_43_type_token": "MATTR",
         "f_44_mean_word_length": "word len", "f_21_that_verb_comp": "that-cl"}
feats = {k: v for k, v in feats.items() if k in m.columns}
t = (m.with_columns(((pl.col("year") - 2005) // 3 * 3 + 2005).alias("years"))
     .group_by("years").agg(pl.len().alias("n"), *[pl.col(k).mean().round(2).alias(v) for k, v in feats.items()])
     .sort("years").with_columns(pl.format("{}-{}", "years", (pl.col("years") + 2).clip(upper_bound=2026)).alias("years")))
pl.Config.set_tbl_cols(20); pl.Config.set_tbl_width_chars(220); pl.Config.set_tbl_hide_dataframe_shape(True)
print(t)
pre = m.filter(pl.col("year") <= 2022); post = m.filter(pl.col("year") >= 2023)
print("\nper paper: mean 2005-2022 vs 2023-2026, difference in pre-period SDs")
for k, v in feats.items():
    d = (post[k].mean() - pre[k].mean()) / pre[k].std()
    print(f"  {v:<9} {pre[k].mean():8.2f} {post[k].mean():8.2f}  {d:+.2f}")
print("words per paper:", m["n_words"].median())
