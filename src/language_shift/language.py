"""The last pipeline step: the language of the plain text, with lingua (decided 2026-12-03; replaces the
function-word check of 2026-11-27).

    text, found, problems = detect_language(plain_text)
    found == [{"language": "ENGLISH", "confidence": 0.97, "words": 1000}]

Only the first LANGUAGE_WORDS words count, without the placeholders MATHEXPR, CITEREF and XREF (words of no
language). lingua compares letter n-gram frequencies with its models of all its languages, in its default
high-accuracy mode (about 170 MB per process): the low-accuracy mode called 20% of the parsed papers Dutch,
Portuguese, Esperanto... from 500 words on (2026-12-03). It has no randomness and no seed, so the same text always
gives the same language. Under MIN_LANGUAGE_WORDS words it guesses wildly ("We study the
model." -> Tsonga), so the language is left "": such a paper is excluded as short anyway.
The text is returned unchanged; parse.py excludes a paper whose language is not English.
"""

from __future__ import annotations

import re
from functools import cache

from lingua import LanguageDetector, LanguageDetectorBuilder

from language_shift.latex_math import MATH_TOKEN
from language_shift.latex_refs import CITE_TOKEN, REF_TOKEN

LANGUAGE_WORDS = 1000
MIN_LANGUAGE_WORDS = 100
_PLACEHOLDER = re.compile(rf"\b(?:{MATH_TOKEN}|{CITE_TOKEN}|{REF_TOKEN})\b")


@cache
def _detector() -> LanguageDetector:
    """Built once per process, on first use."""
    return LanguageDetectorBuilder.from_all_languages().build()


def detect_language(text: str) -> tuple[str, list[dict], list]:
    words = [w for w in _PLACEHOLDER.sub(" ", text).split() if re.search(r"[^\W\d_]", w)][:LANGUAGE_WORDS]
    if len(words) < MIN_LANGUAGE_WORDS:
        return text, [{"language": "", "confidence": 0.0, "words": len(words)}], []
    best = _detector().compute_language_confidence_values(" ".join(words))[0]
    return text, [{"language": best.language.name, "confidence": round(best.value, 4), "words": len(words)}], []
