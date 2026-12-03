"""Prose of each paper -> Biber features of the whole paper (one source of features.combined()).

    uv run python -m language_shift.tag              # every parsed paper of the sample not tagged yet
    uv run python -m language_shift.tag 2508.04926v1 # only these (tags again if done)

Output: data/features/biber/<id>.parquet, one row per paper: paper, n_words (real words) and the 67 pybiber
features. paper_features() reads them all.

The whole prose is one document (decided 2026-12-03; until then windows of at least 500 words, averaged per
paper; those files are in data_depricated/biber_windows/). A real word is a token that is not punctuation or a
placeholder (MATHEXPR, CITEREF, XREF).

Placeholders stay in the text so the tagger parses whole sentences (what math does to the sentence around it
counts), but they count nowhere: their effect would depend on the placeholder string, and their share of the
words falls over time. pybiber runs with normalize=False, then:
    f_16_other_nouns  minus the placeholders tagged NOUN or PROPN (pybiber counts both)
    rates             count * 1000 / n_words
    f_43              MATTR (moving-average type-token ratio, window of 100; pybiber's default, which does not
                      depend on the length of the paper), over lowercase tokens matching ^[a-z]+$ as token_tag
                      pairs, as pybiber computes it, without the placeholders
    f_44              mean word length, recomputed as pybiber does without the placeholders
Math and citations are features of their own, from the parse (features.prose_rates()).

Tagging as in the EMNLP 2026 paper (scripts/02_get_biber_features.py): en_core_web_trf without NER,
pybiber (0.3.1 here), a new CorpusProcessor per batch (here: per paper), which avoided inflated
f_23_wh_clause values; a paper with f_23_wh_clause >= 1000 stops the run.

Papers not in English never get here: the download leaves them out (language step, lingua; since 2026-12-03).
"""

from __future__ import annotations

import argparse
from collections import Counter

import polars as pl
import pybiber as pb
import spacy

from language_shift.arxiv_source import DATA_DIR
from language_shift.pipeline import PROSE_DIR

BIBER_DIR = DATA_DIR.parent / "features" / "biber"
PLACEHOLDERS = ["MATHEXPR", "CITEREF", "XREF"]
NOT_RATES = ["f_43_type_token", "f_44_mean_word_length"]
MATTR_WINDOW = 100  # pybiber's default


def mattr(items: list, window: int = MATTR_WINDOW) -> float | None:
    """Moving-average type-token ratio: the mean type-token ratio of every run of `window` consecutive items
    (Covington & McFall 2010); None if there are fewer items than that."""
    if len(items) < window:
        return None
    counts = Counter(items[:window])
    ratios = [len(counts)]
    for new, old in zip(items[window:], items):
        counts[new] += 1
        counts[old] -= 1
        if not counts[old]:
            del counts[old]
        ratios.append(len(counts))
    return sum(ratios) / len(ratios) / window


def _real_words(tokens: pl.DataFrame) -> pl.Expr:
    return ~pl.col("token").str.contains("^[[:punct:]]+$") & ~pl.col("token").is_in(PLACEHOLDERS)


def biber_without_placeholders(tokens: pl.DataFrame) -> pl.DataFrame:
    """pybiber features per doc_id (rates per 1000 tokens) with the placeholders counted nowhere."""
    counts = pb.biber(tokens, normalize=False)
    placeholder = pl.col("token").is_in(PLACEHOLDERS)
    per_doc = tokens.group_by("doc_id").agg(
        _real_words(tokens).sum().alias("doc_total"),
        (placeholder & pl.col("pos").is_in(["NOUN", "PROPN"])).sum().alias("placeholder_nouns"))
    words = (tokens.filter(~placeholder)
             .with_columns(pl.col("token").str.to_lowercase())
             .filter(pl.col("token").str.contains("^[a-z]+$")))
    derived = words.group_by("doc_id", maintain_order=True).agg(
        pl.concat_str("token", pl.col("tag").str.to_lowercase(), separator="_")
        .map_batches(lambda pairs: pl.Series([mattr(pairs.to_list())]), returns_scalar=True,
                     return_dtype=pl.Float64).alias("f_43_type_token"),
        pl.col("token").str.len_chars().mean().alias("f_44_mean_word_length"))
    rates = [c for c in counts.columns if c.startswith("f_") and c not in NOT_RATES]
    out = (counts.drop(NOT_RATES)
            .join(per_doc, on="doc_id")
            .join(derived, on="doc_id", how="left")
            .with_columns(pl.col("f_16_other_nouns") - pl.col("placeholder_nouns"))
            .with_columns(pl.col(rates).cast(pl.Float64) * 1000 / pl.col("doc_total"))
            .drop("doc_total", "placeholder_nouns")
            .select(counts.columns))
    if (bad := out.filter(pl.col("f_23_wh_clause") >= 1000)).height:
        raise AssertionError(f"f_23_wh_clause >= 1000 in {bad['doc_id'].to_list()}")
    return out


def tag_paper(paper: str, text: str, tagger) -> pl.DataFrame:
    """One row: paper, n_words (real words) and the 67 Biber features."""
    df = pl.DataFrame({"doc_id": [paper], "text": [text]})
    tokens = pb.CorpusProcessor().process_corpus(df, nlp_model=tagger, n_process=1, show_progress=False)
    n_words = tokens.filter(_real_words(tokens)).height
    info = pl.DataFrame({"doc_id": [paper], "paper": [paper], "n_words": [n_words]})
    features = biber_without_placeholders(tokens)
    return info.join(features, on="doc_id").select("paper", "n_words", *[c for c in features.columns if c != "doc_id"])


def paper_features(pattern: str = "*.parquet") -> pl.DataFrame:
    """One row per paper: the tagger's output for all papers tagged so far."""
    return pl.read_parquet(BIBER_DIR / pattern)


def main() -> None:
    from language_shift.parse import is_ok, sample_papers

    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("ids", nargs="*", help="papers to (re)tag; default: the parsed sample not tagged yet")
    ap.add_argument("--gpu", action="store_true", help="spaCy on the GPU (CUDA or Apple MPS)")
    ap.add_argument("--threads", type=int, default=4, help="CPU threads for the transformer")
    args = ap.parse_args()
    papers = args.ids or [d for d in sample_papers()["dir"]
                          if is_ok(d)  # parsed and not excluded
                          and not (BIBER_DIR / f"{d}.parquet").exists()]
    if args.gpu:
        spacy.require_gpu()
    else:
        import torch
        torch.set_num_threads(args.threads)
    tagger = spacy.load("en_core_web_trf", disable=["ner"])
    tagger.max_length = 5_000_000  # whole papers, not only 1M characters
    BIBER_DIR.mkdir(parents=True, exist_ok=True)
    for i, paper in enumerate(papers, 1):
        text = (PROSE_DIR / f"{paper}.txt").read_text(encoding="utf-8")
        out = tag_paper(paper, text, tagger)
        tmp = BIBER_DIR / f"{paper}.parquet.part"
        out.write_parquet(tmp)
        tmp.rename(tmp.with_suffix(""))  # no half-written file under the final name
        print(f"[{i}/{len(papers)}] {paper}: {out['n_words'][0]} words", flush=True)


if __name__ == "__main__":
    main()
