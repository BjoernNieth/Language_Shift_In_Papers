"""Tests for language_shift.tag: the placeholder correction and MATTR
(tagged with en_core_web_sm here, en_core_web_trf in the real run).

    uv run pytest tests/test_tag.py -v
"""

from collections import Counter

import polars as pl
import pybiber as pb
import pytest
import spacy

from language_shift import tag
from language_shift.tag import biber_without_placeholders, mattr, tag_paper

PLACEHOLDERS = ["MATHEXPR", "CITEREF", "XREF"]


@pytest.fixture(scope="module")
def nlp():
    return spacy.load("en_core_web_sm", disable=["ner"])


def tokens(nlp, texts):
    df = pl.DataFrame({"doc_id": [f"d{k}" for k in range(len(texts))], "text": texts})
    return pb.CorpusProcessor().process_corpus(df, nlp_model=nlp, n_process=1, show_progress=False)


TEXT = ("The results that we obtained were surprisingly robust, which suggests that the method "
        "generalizes. However, we did not test it on larger graphs because of the cost. ") * 10  # 270 words


def test_mattr_is_the_mean_type_token_ratio_of_every_window():
    assert mattr(["a", "b", "a", "c"], window=2) == pytest.approx((2 + 2 + 2) / 3 / 2)
    assert mattr(["a", "a", "a", "b"], window=3) == pytest.approx((1 / 3 + 2 / 3) / 2)
    assert mattr(["a"], window=2) is None


def test_without_placeholders_it_equals_pybiber(nlp):
    toks = tokens(nlp, [TEXT])
    ours = biber_without_placeholders(toks)
    theirs = pb.biber(toks)  # MATTR over 100 tokens: the text has over 200 alphabetic tokens
    assert ours.columns == theirs.columns
    for c in ours.columns[1:]:
        assert ours[c][0] == pytest.approx(theirs[c][0]), c


def test_placeholders_count_nowhere(nlp):
    toks = tokens(nlp, [TEXT + "We show that MATHEXPR converges CITEREF and see Table XREF. " * 10])
    raw = pb.biber(toks, normalize=False)
    ours = biber_without_placeholders(toks)
    words = toks.filter(~pl.col("token").str.contains("^[[:punct:]]+$"))
    is_ph = pl.col("token").is_in(PLACEHOLDERS)
    total = words.filter(~is_ph).height
    ph_nouns = toks.filter(is_ph & pl.col("pos").is_in(["NOUN", "PROPN"])).height
    assert ph_nouns > 0
    assert ours["f_16_other_nouns"][0] == pytest.approx((raw["f_16_other_nouns"][0] - ph_nouns) * 1000 / total)
    assert ours["f_01_past_tense"][0] == pytest.approx(raw["f_01_past_tense"][0] * 1000 / total)
    no_ph = toks.filter(~is_ph).with_columns(pl.col("token").str.to_lowercase()).filter(
        pl.col("token").str.contains("^[a-z]+$"))
    assert ours["f_44_mean_word_length"][0] == pytest.approx(no_ph["token"].str.len_chars().mean())
    pairs = (no_ph["token"] + "_" + no_ph["tag"].str.to_lowercase()).to_list()
    by_hand = sum(len(Counter(pairs[i:i + 100])) / 100 for i in range(len(pairs) - 99)) / (len(pairs) - 99)
    assert ours["f_43_type_token"][0] == pytest.approx(by_hand)
    assert ours["f_43_type_token"][0] != pytest.approx(raw["f_43_type_token"][0])


def test_a_paper_is_one_row(nlp):
    row = tag_paper("2401.00001v1", TEXT + "We show that MATHEXPR holds CITEREF. See XREF.", nlp)
    assert row.height == 1 and row["paper"][0] == "2401.00001v1"
    assert row["n_words"][0] == 270 + 5  # We show that holds See; placeholders and punctuation are no words
    assert row.columns == ["paper", "n_words"] + [c for c in row.columns if c.startswith("f_")]
    assert len(row.columns) == 2 + 67


def test_paper_features_reads_one_row_per_paper(tmp_path, monkeypatch, nlp):
    monkeypatch.setattr(tag, "BIBER_DIR", tmp_path)
    for paper in ["a", "b"]:
        tag_paper(paper, TEXT, nlp).write_parquet(tmp_path / f"{paper}.parquet")
    assert sorted(tag.paper_features()["paper"]) == ["a", "b"]
