"""Tests for language_shift.tag: windows (spaCy sentence splitter) and the placeholder correction
(tagged with en_core_web_sm here, en_core_web_trf in the real run).

    uv run pytest tests/test_tag.py -v
"""

import polars as pl
import pybiber as pb
import pytest
import spacy

from language_shift.tag import biber_without_placeholders, windows


@pytest.fixture(scope="module")
def nlp():
    return spacy.load("en_core_web_sm", disable=["ner"])


def tokens(nlp, texts):
    df = pl.DataFrame({"doc_id": [f"d{k}" for k in range(len(texts))], "text": texts})
    return pb.CorpusProcessor().process_corpus(df, nlp_model=nlp, n_process=1, show_progress=False)


def test_windows_of_whole_sentences_last_short_one_dropped(nlp):
    sentence = "This short sentence has exactly eight words in it. "  # 9 words, 1 punctuation
    out = windows(nlp(sentence * 120))  # 1080 words
    # a window closes after the sentence that brings it to 500 words: 56 sentences = 504 words
    assert len(out) == 2  # 504 + 504; the rest (72 words) is dropped
    assert all(w.endswith("in it.") for w in out)


def test_placeholders_are_not_words_of_a_window(nlp):
    sentence = "We show that MATHEXPR holds for MATHEXPR CITEREF. "  # 5 words, 3 placeholders
    assert windows(nlp(sentence * 99)) == []  # 495 real words: no window
    assert len(windows(nlp(sentence * 100))) == 1


def test_a_long_sentence_is_cut_at_the_cap(nlp):
    (window,) = windows(nlp("word " * 600 + "."))
    assert len(window.split()) == 550


TEXT = ("The results that we obtained were surprisingly robust, which suggests that the method "
        "generalizes. However, we did not test it on larger graphs because of the cost. ") * 5


def test_without_placeholders_it_equals_pybiber(nlp):
    toks = tokens(nlp, [TEXT])
    ours = biber_without_placeholders(toks)
    theirs = pb.biber(toks, force_ttr=True)
    assert ours.columns == theirs.columns
    for c in ours.columns[1:]:
        assert ours[c][0] == pytest.approx(theirs[c][0]), c


def test_placeholders_count_nowhere(nlp):
    toks = tokens(nlp, [TEXT + "We show that MATHEXPR converges CITEREF and see Table XREF. " * 3])
    raw = pb.biber(toks, normalize=False, force_ttr=True)
    ours = biber_without_placeholders(toks)
    words = toks.filter(~pl.col("token").str.contains("^[[:punct:]]+$"))
    is_ph = pl.col("token").is_in(["MATHEXPR", "CITEREF", "XREF"])
    total = words.filter(~is_ph).height
    ph_nouns = toks.filter(is_ph & pl.col("pos").is_in(["NOUN", "PROPN"])).height
    assert ph_nouns > 0
    assert ours["f_16_other_nouns"][0] == pytest.approx((raw["f_16_other_nouns"][0] - ph_nouns) * 1000 / total)
    assert ours["f_01_past_tense"][0] == pytest.approx(raw["f_01_past_tense"][0] * 1000 / total)
    no_ph = toks.filter(~is_ph).with_columns(pl.col("token").str.to_lowercase()).filter(
        pl.col("token").str.contains("^[a-z]+$"))
    assert ours["f_44_mean_word_length"][0] == pytest.approx(no_ph["token"].str.len_chars().mean())
