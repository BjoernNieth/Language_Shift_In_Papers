"""Tests for language_shift.language: the last pipeline step, the language of the plain text (lingua).

    uv run pytest tests/test_language.py -v
"""

import pytest

from language_shift.language import LANGUAGE_WORDS, MIN_LANGUAGE_WORDS, detect_language

ENGLISH = "We show that the model is stable. In this paper, the proof of MATHEXPR is given for a class of maps."
TERSE = "Key findings: early onset detectable via MATHEXPR. Ablation confirms robustness of the pipeline design."
FRENCH = "Il existe trois constantes MATHEXPR pouvant dépendre de MATHEXPR telles que lorsque la suite converge."


def language(text: str) -> str:
    """The language of a paper-length text: the sample repeated to well over MIN_LANGUAGE_WORDS words."""
    return detect_language(" ".join([text] * 30))[1][0]["language"]


@pytest.mark.parametrize("text", [ENGLISH, TERSE])
def test_english_is_english(text):
    assert language(text) == "ENGLISH"


@pytest.mark.parametrize("text", [
    "Затем приходит сигнал о их столкновении в момент времени MATHEXPR.",
    FRENCH,
    "ÉÅ ÌÅÇËÏ ËÌÁÓÓÉÆÉÃÉÒÕÀÔÓÑ ÎÅÐÏÓÒÅÄÓÔ×ÅÎÎÙÍ ×ÙÞÉÓÌÅÎÉÅÍ the",  # Russian read in the wrong encoding
])
def test_other_languages_are_not_english(text):
    assert language(text) not in ("ENGLISH", "")


def test_no_words_means_no_language():
    _, found, _ = detect_language("MATHEXPR CITEREF XREF. MATHEXPR,")
    assert found == [{"language": "", "confidence": 0.0, "words": 0}]


def test_the_text_stays_and_only_the_first_words_count():
    text = " ".join([ENGLISH] * (LANGUAGE_WORDS // 10)) + " " + " ".join([FRENCH] * 300)
    out, found, problems = detect_language(text)
    assert out == text and problems == []
    assert found[0]["language"] == "ENGLISH" and found[0]["words"] == LANGUAGE_WORDS
    assert LANGUAGE_WORDS == 1000


def test_the_same_text_gives_the_same_result():  # lingua has no randomness (and no seed)
    assert detect_language(FRENCH) == detect_language(FRENCH)


def test_a_few_words_get_no_language():
    # lingua guesses wildly on a few words ("Text more." -> Icelandic, "We study the model." -> Tsonga)
    for text in ["Text more.", "We study the model.", "The proof is short.", "Introduction"]:
        assert detect_language(text)[1][0]["language"] == ""
    assert MIN_LANGUAGE_WORDS == 100
