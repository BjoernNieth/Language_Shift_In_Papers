"""Prose of each paper -> Biber features per window of at least 500 words, and their mean per paper.

    uv run python -m language_shift.tag              # every parsed paper of the sample not tagged yet
    uv run python -m language_shift.tag 2508.04926v1 # only these (tags again if done)

Output: data/features/biber/<id>.parquet, one row per window with paper, window (0, 1, ...),
n_words and the 67 pybiber features. paper_means() gives one row per paper (the mean over its windows).

Windows (research plan, 2026-11-25): whole sentences (split by en_core_web_sm) until the window has at
least 500 real words, cut hard at 550. A real word is a token that is not punctuation, space or a
placeholder (MATHEXPR, CITEREF, XREF). The whole paper is cut into consecutive windows; a last
window under 500 words is dropped.

Placeholders stay in the text so the tagger parses whole sentences, but they count nowhere. pybiber
runs with normalize=False, then:
    f_16_other_nouns  minus the placeholders tagged NOUN or PROPN (pybiber counts both)
    rates             count * 1000 / doc_total, doc_total = non-punctuation tokens minus placeholders
    f_43, f_44        type-token ratio and mean word length, recomputed as pybiber does
                      (lowercase tokens matching ^[a-z]+$, TTR of token_tag) without the placeholders

Tagging as in the EMNLP 2026 paper (scripts/02_get_biber_features.py): en_core_web_trf without NER,
pybiber (0.3.1 here) with force_ttr=True, a new CorpusProcessor per batch (here: per paper), which
avoided inflated f_23_wh_clause values; a window with f_23_wh_clause >= 1000 stops the run.
"""

from __future__ import annotations

import argparse

import polars as pl
import pybiber as pb
import spacy

from language_shift.arxiv_source import DATA_DIR
from language_shift.pipeline import PROSE_DIR

BIBER_DIR = DATA_DIR.parent / "features" / "biber"
WINDOW, CAP = 500, 550
PLACEHOLDERS = ["MATHEXPR", "CITEREF", "XREF"]
NOT_RATES = ["f_43_type_token", "f_44_mean_word_length"]


def _is_word(token) -> bool:
    return not (token.is_punct or token.is_space or token.text in PLACEHOLDERS)


def windows(doc, size: int = WINDOW, cap: int = CAP) -> list[str]:
    out, sents, n = [], [], 0
    for sent in doc.sents:
        sents.append(sent)
        n += sum(map(_is_word, sent))
        if n >= size:
            out.append(_capped(sents, cap))
            sents, n = [], 0
    return out


def _capped(sents, cap: int) -> str:
    parts, n = [], 0
    for token in (t for s in sents for t in s):
        parts.append(token.text_with_ws)
        n += _is_word(token)
        if n >= cap:
            break
    return "".join(parts).strip()


def biber_without_placeholders(tokens: pl.DataFrame) -> pl.DataFrame:
    """pybiber features per doc_id (rates per 1000 tokens) with the placeholders counted nowhere."""
    counts = pb.biber(tokens, normalize=False, force_ttr=True)
    placeholder = pl.col("token").is_in(PLACEHOLDERS)
    per_doc = tokens.group_by("doc_id").agg(
        (~pl.col("token").str.contains("^[[:punct:]]+$") & ~placeholder).sum().alias("doc_total"),
        (placeholder & pl.col("pos").is_in(["NOUN", "PROPN"])).sum().alias("placeholder_nouns"))
    words = (tokens.filter(~placeholder)
             .with_columns(pl.col("token").str.to_lowercase())
             .filter(pl.col("token").str.contains("^[a-z]+$")))
    derived = words.group_by("doc_id").agg(
        pl.concat_str("token", pl.col("tag").str.to_lowercase(), separator="_").n_unique()
        .truediv(pl.len()).alias("f_43_type_token"),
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


def tag_paper(paper: str, text: str, splitter, tagger) -> pl.DataFrame | None:
    """Biber features for each window of one paper; None if the paper has no full window."""
    texts = windows(splitter(text))
    if not texts:
        return None
    ids = [f"{paper}#{k:04d}" for k in range(len(texts))]
    df = pl.DataFrame({"doc_id": ids, "text": texts})
    tokens = pb.CorpusProcessor().process_corpus(df, nlp_model=tagger, n_process=1, show_progress=False)
    features = biber_without_placeholders(tokens)
    n_words = [sum(map(_is_word, splitter(t))) for t in texts]
    info = pl.DataFrame({"doc_id": ids, "paper": [paper] * len(texts),
                         "window": list(range(len(texts))), "n_words": n_words})
    return info.join(features, on="doc_id", how="left", maintain_order="left")


def paper_means(pattern: str = "*.parquet") -> pl.DataFrame:
    """One row per paper: n_windows and the mean of each feature over its windows."""
    windows_ = pl.read_parquet(BIBER_DIR / pattern)
    return windows_.group_by("paper").agg(pl.len().alias("n_windows"), pl.col("^f_.*$").mean())


def main() -> None:
    from language_shift.parse import ROWS_DIR, latex_papers

    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("ids", nargs="*", help="papers to (re)tag; default: the parsed sample not tagged yet")
    ap.add_argument("--gpu", action="store_true", help="spaCy on the GPU (CUDA or Apple MPS)")
    ap.add_argument("--threads", type=int, default=4, help="CPU threads for the transformer")
    args = ap.parse_args()
    papers = args.ids or [d for d in latex_papers(76)["dir"]
                          if (ROWS_DIR / f"{d}.json").exists()
                          and not (BIBER_DIR / f"{d}.parquet").exists()]
    if args.gpu:
        spacy.require_gpu()
    else:
        import torch
        torch.set_num_threads(args.threads)
    splitter = spacy.load("en_core_web_sm", disable=["ner"])
    tagger = spacy.load("en_core_web_trf", disable=["ner"])
    splitter.max_length = tagger.max_length = 5_000_000  # whole papers, not only 1M characters
    BIBER_DIR.mkdir(parents=True, exist_ok=True)
    for i, paper in enumerate(papers, 1):
        out = tag_paper(paper, (PROSE_DIR / f"{paper}.txt").read_text(encoding="utf-8"), splitter, tagger)
        if out is None:
            print(f"[{i}/{len(papers)}] {paper}: shorter than one window, skipped", flush=True)
            continue
        tmp = BIBER_DIR / f"{paper}.parquet.part"
        out.write_parquet(tmp)
        tmp.rename(tmp.with_suffix(""))  # no half-written file under the final name
        print(f"[{i}/{len(papers)}] {paper}: {out.height} windows", flush=True)


if __name__ == "__main__":
    main()
