"""
Readability measurement service (`textstat` + offline pyphen Flesch-Kincaid fallback).

Computes Flesch-Kincaid grade level, Flesch reading ease, and average sentence
length for English legal clauses and plain-English explanations.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

logger = logging.getLogger(__name__)

APPROX_READABILITY_NOTE = (
    "Readability scores use approximate automated formulas (Flesch-Kincaid) for English text only."
)
ENGLISH_ONLY_NOTE = "Readability formulas are supported for English text only."

_SENTENCE_BREAK_RE = re.compile(r"(?<=[.!?])\s+")
_WORD_RE = re.compile(r"[A-Za-z0-9]+(?:'[A-Za-z0-9]+)?")
_VOWEL_GROUP_RE = re.compile(r"[aeiouy]+", re.IGNORECASE)

_ABBREVIATIONS = (
    "Rs.", "No.", "Inc.", "Ltd.", "Corp.", "Co.", "L.L.C.", "U.S.",
    "Sec.", "Art.", "v.", "e.g.", "i.e.", "etc.", "Mr.", "Mrs.", "Dr.",
)


@dataclass(frozen=True)
class ReadabilityMetrics:
    """Computed English readability metrics for a single passage."""

    flesch_kincaid_grade: float | None
    reading_ease: float | None
    avg_sentence_length: float | None
    word_count: int
    sentence_count: int
    language: str
    note: str


def _has_cmudict() -> bool:
    """Check whether NLTK cmudict is already available locally without triggering downloads."""
    try:
        import nltk  # type: ignore[import-untyped]

        nltk.data.find("corpora/cmudict")
        return True
    except Exception:
        return False


def _get_pyphen_dict():
    """Return a cached English Pyphen hyphenator when installed."""
    try:
        import pyphen  # type: ignore[import-untyped]

        return pyphen.Pyphen(lang="en_US")
    except Exception:
        return None


_PYPHEN_EN = _get_pyphen_dict()
_USE_TEXTSTAT = _has_cmudict()


def _count_sentences(text: str) -> int:
    """Estimate sentence count robustly without breaking on decimals or legal abbreviations."""
    cleaned = (text or "").strip()
    if not cleaned:
        return 0
    protected = re.sub(r"(\d)\.(\d)", r"\1<DOT>\2", cleaned)
    for abbr in _ABBREVIATIONS:
        protected = protected.replace(abbr, abbr[:-1] + "<DOT>")
    parts = [p for p in _SENTENCE_BREAK_RE.split(protected) if re.search(r"[A-Za-z0-9]", p)]
    return max(1, len(parts))


def _count_word_syllables(word: str) -> int:
    """Count syllables via Pyphen hyphenation positions with vowel-group fallback."""
    alpha = re.sub(r"[^a-zA-Z]", "", word).lower()
    if not alpha:
        return 1 if word else 0
    if len(alpha) <= 3:
        return 1

    if _PYPHEN_EN is not None:
        positions = _PYPHEN_EN.positions(alpha)
        if positions:
            return max(1, len(positions) + 1)

    trimmed = re.sub(r"(?:es|ed|e)$", "", alpha)
    if not trimmed:
        trimmed = alpha
    groups = _VOWEL_GROUP_RE.findall(trimmed)
    return max(1, len(groups))


def compute_readability(text: str | None, language: str = "en") -> ReadabilityMetrics:
    """
    Compute Flesch-Kincaid grade, Flesch reading ease, and average sentence length
    for English text. Returns None metrics gracefully on empty or non-English text.
    """
    lang = (language or "en").lower().strip()
    if lang != "en":
        return ReadabilityMetrics(
            flesch_kincaid_grade=None,
            reading_ease=None,
            avg_sentence_length=None,
            word_count=0,
            sentence_count=0,
            language=lang,
            note=ENGLISH_ONLY_NOTE,
        )

    cleaned = (text or "").strip()
    if not cleaned:
        return ReadabilityMetrics(
            flesch_kincaid_grade=None,
            reading_ease=None,
            avg_sentence_length=None,
            word_count=0,
            sentence_count=0,
            language=lang,
            note=APPROX_READABILITY_NOTE,
        )

    words = _WORD_RE.findall(cleaned)
    word_count = len(words)
    if word_count == 0:
        return ReadabilityMetrics(
            flesch_kincaid_grade=None,
            reading_ease=None,
            avg_sentence_length=None,
            word_count=0,
            sentence_count=0,
            language=lang,
            note=APPROX_READABILITY_NOTE,
        )

    sentence_count = _count_sentences(cleaned)

    if _USE_TEXTSTAT:
        try:
            import textstat  # type: ignore[import-untyped]

            fk = round(float(textstat.flesch_kincaid_grade(cleaned)), 2)
            ease = round(float(textstat.flesch_reading_ease(cleaned)), 2)
            asl = round(float(textstat.avg_sentence_length(cleaned)), 2)
            return ReadabilityMetrics(
                flesch_kincaid_grade=fk,
                reading_ease=ease,
                avg_sentence_length=asl,
                word_count=word_count,
                sentence_count=sentence_count,
                language=lang,
                note=APPROX_READABILITY_NOTE,
            )
        except Exception as exc:
            logger.debug("Falling back from textstat due to runtime error: %s", exc)

    syllables = sum(_count_word_syllables(w) for w in words)
    asl_val = word_count / max(1, sentence_count)
    asw_val = syllables / max(1, word_count)

    fk_grade = 0.39 * asl_val + 11.8 * asw_val - 15.59
    reading_ease = 206.835 - 1.015 * asl_val - 84.6 * asw_val

    return ReadabilityMetrics(
        flesch_kincaid_grade=round(fk_grade, 2),
        reading_ease=round(reading_ease, 2),
        avg_sentence_length=round(asl_val, 2),
        word_count=word_count,
        sentence_count=sentence_count,
        language=lang,
        note=APPROX_READABILITY_NOTE,
    )
