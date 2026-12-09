"""
Deterministic legal fact extraction and normalization helpers.

Pure Python (no LLM or network calls). Supports Indian and US numeric formats,
currencies, percentages, durations, dates, defined terms, obligation modals, and
negation parity for Layer 1 faithfulness verification.
"""

from __future__ import annotations

import re
from typing import Any

_UNIT_WORDS: dict[str, int] = {
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
}

_SCALE_WORDS: dict[str, float] = {
    "hundred": 100.0,
    "thousand": 1_000.0,
    "k": 1_000.0,
    "lakh": 100_000.0,
    "lakhs": 100_000.0,
    "lac": 100_000.0,
    "lacs": 100_000.0,
    "million": 1_000_000.0,
    "mn": 1_000_000.0,
    "crore": 10_000_000.0,
    "crores": 10_000_000.0,
    "cr": 10_000_000.0,
    "billion": 1_000_000_000.0,
    "bn": 1_000_000_000.0,
}

_MONTH_MAP: dict[str, int] = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}

_CURRENCY_PREFIX_RE = re.compile(
    r"(?i)(?:rs\.?|inr|₹|\$|usd|us\$|eur|€|gbp|£)\s*"
)
_CURRENCY_CODE_MAP: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?i)(?:₹|\brs\.?|\binr\b)"), "INR"),
    (re.compile(r"(?i)(?:\$|\busd\b|\bus\$)"), "USD"),
    (re.compile(r"(?i)(?:€|\beur\b)"), "EUR"),
    (re.compile(r"(?i)(?:£|\bgbp\b)"), "GBP"),
]

_WORD_NUM_TOKEN_PATTERN = (
    r"(?:"
    + "|".join(sorted([*_UNIT_WORDS.keys(), "hundred", "thousand", "lakh", "lakhs", "lac", "lacs", "million", "crore", "crores", "billion"], key=len, reverse=True))
    + r")"
)

_PAREN_WORD_DIGIT_RE = re.compile(
    rf"(?i)\b({_WORD_NUM_TOKEN_PATTERN}(?:[-\s]+{_WORD_NUM_TOKEN_PATTERN})*)\s*\(\s*([\d,]+(?:\.\d+)?)\s*\)"
)

_NUMERIC_SCALE_RE = re.compile(
    r"(?i)(?:(rs\.?|inr|₹|\$|usd|us\$|eur|€|gbp|£)\s*)?"
    r"(\d[\d,]*(?:\.\d+)?)"
    r"(?:\s*(hundred|thousand|k|lakhs?|lacs?|million|mn|crores?|cr|billion|bn)\b)?"
)

_WORD_ONLY_NUMBER_RE = re.compile(
    rf"(?i)\b({_WORD_NUM_TOKEN_PATTERN}(?:[-\s]+{_WORD_NUM_TOKEN_PATTERN})*)\b"
)

_PERCENT_RE = re.compile(
    r"(?i)(\d[\d,]*(?:\.\d+)?)\s*(%|percent\b|per\s+cent\b)"
)

_DURATION_UNIT_MAP: dict[str, str] = {
    "day": "day",
    "days": "day",
    "business day": "day",
    "business days": "day",
    "calendar day": "day",
    "calendar days": "day",
    "week": "week",
    "weeks": "week",
    "month": "month",
    "months": "month",
    "year": "year",
    "years": "year",
    "yr": "year",
    "yrs": "year",
    "hour": "hour",
    "hours": "hour",
}

_DURATION_RE = re.compile(
    r"(?i)\b((?:\d[\d,]*(?:\.\d+)?|"
    + rf"{_WORD_NUM_TOKEN_PATTERN}(?:[-\s]+{_WORD_NUM_TOKEN_PATTERN})*"
    + r")(?:\s*\(\s*\d[\d,]*(?:\.\d+)?\s*\))?)\s+"
    r"(business\s+days?|calendar\s+days?|days?|weeks?|months?|years?|yrs?|hours?)\b"
)

_MONTH_NAMES = "|".join(sorted(_MONTH_MAP.keys(), key=len, reverse=True))
_DATE_MONTH_FIRST_RE = re.compile(
    rf"(?i)\b({_MONTH_NAMES})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:,\s*|\s+)(\d{{4}})\b"
)
_DATE_DAY_FIRST_RE = re.compile(
    rf"(?i)\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:day\s+of\s+)?({_MONTH_NAMES})\.?(?:,\s*|\s+)(\d{{4}})\b"
)
_DATE_ISO_RE = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
_DATE_SLASH_RE = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{2,4})\b")

_NEGATION_RE = re.compile(
    r"(?i)\b(?:"
    r"not|no|never|neither|nor|none|nothing|nowhere|nobody|"
    r"without|except|unless|prohibit(?:s|ed|ing)?|forbid(?:s|den)?|"
    r"don't|doesn't|didn't|won't|wouldn't|shan't|shouldn't|"
    r"can't|cannot|couldn't|mustn't|isn't|aren't|wasn't|weren't|hasn't|haven't|hadn't"
    r")\b"
)

# Modal strength scale:
#   3 = strict obligation or strict prohibition (shall/must/will, shall not/must not/may not/cannot)
#   2 = recommendation / advisory (should/ought to)
#   1 = permission (may/can/permitted to/at its option)
#   0 = no modal detected
_OBLIGATION_OR_PROHIBITION_RE = re.compile(
    r"(?i)\b(?:"
    r"shall(?:\s+not)?|must(?:\s+not)?|may\s+not|cannot|can\s+not|"
    r"neither\b.{0,40}\b(?:may|can)|no\s+party\s+(?:may|can)|"
    r"will(?:\s+not)?|won't|shan't|mustn't|can't|"
    r"agree(?:s)?\s+to|undertake(?:s)?\s+to|covenant(?:s)?\s+to|"
    r"is\s+required\s+to|are\s+required\s+to|is\s+obligated\s+to|are\s+obligated\s+to|"
    r"prohibited\s+from|forbidden\s+from"
    r")\b"
)
_ADVISORY_RE = re.compile(r"(?i)\b(?:should(?:\s+not)?|shouldn't|ought\s+(?:not\s+)?to)\b")
_PERMISSION_RE = re.compile(
    r"(?i)\b(?:may(?!\s+not\b)|can(?!\s+not\b)|permitted\s+to|allowed\s+to|"
    r"has\s+(?:the\s+)?(?:permission|right|option)\s+to|have\s+(?:the\s+)?(?:permission|right|option)\s+to)\b"
)

_DEFINED_QUOTED_RE = re.compile(r'["\u201c]([^"\u201d]{2,60})["\u201d]')
_CRITICAL_TERMS = (
    "unlimited",
    "irrevocable",
    "exclusive",
    "perpetual",
    "sole discretion",
    "consequential damages",
    "liquidated damages",
    "indemnify",
    "indemnification",
    "waive",
    "waiver",
    "arbitration",
    "auto-renew",
    "automatic renewal",
    "cap on liability",
)


def _words_to_float(phrase: str) -> float | None:
    """Convert English + Indian number words like 'thirty', 'five lakh', 'one crore' into a float."""
    tokens = [t for t in re.split(r"[\s-]+", phrase.strip().lower()) if t and t != "and"]
    if not tokens:
        return None

    total = 0.0
    current = 0.0
    matched_any = False

    for token in tokens:
        if token in _UNIT_WORDS:
            current += _UNIT_WORDS[token]
            matched_any = True
        elif token == "hundred":
            current = (current or 1.0) * 100.0
            matched_any = True
        elif token in _SCALE_WORDS:
            scale = _SCALE_WORDS[token]
            base = current or (1.0 if not matched_any else 0.0)
            if base == 0.0 and total > 0.0:
                total *= scale
            else:
                total += base * scale
            current = 0.0
            matched_any = True
        else:
            return None

    return total + current if matched_any else None


def _detect_currency(snippet: str) -> str | None:
    """Identify canonical currency code from a currency symbol or prefix."""
    for pat, code in _CURRENCY_CODE_MAP:
        if pat.search(snippet):
            return code
    return None


def normalize_number(text: str | None) -> float | None:
    """
    Normalize Indian, US, currency-prefixed, word-based, or parenthetical numbers into float.

    Examples:
        normalize_number("Rs. 5,00,000") -> 500000.0
        normalize_number("500000") -> 500000.0
        normalize_number("5 lakh") -> 500000.0
        normalize_number("thirty (30)") -> 30.0
        normalize_number("50,000") -> 50000.0
    """
    if text is None or not isinstance(text, str):
        return None

    cleaned = text.strip()
    if not cleaned:
        return None

    # Strip percent markers and common currency prefixes for pure number normalization
    cleaned = re.sub(r"(?i)(?:%|percent\b|per\s+cent\b)", " ", cleaned).strip()
    cleaned = _CURRENCY_PREFIX_RE.sub("", cleaned).strip()
    if not cleaned:
        return None

    # Handle 'thirty (30)' pattern explicitly
    paren_match = _PAREN_WORD_DIGIT_RE.fullmatch(cleaned)
    if paren_match:
        return float(paren_match.group(2).replace(",", ""))

    # Direct numeric + optional scale word ('5,00,000', '5 lakh', '1.5 million')
    num_match = re.fullmatch(
        r"(?i)(\d[\d,]*(?:\.\d+)?)(?:\s*(hundred|thousand|k|lakhs?|lacs?|million|mn|crores?|cr|billion|bn))?",
        cleaned,
    )
    if num_match:
        base_val = float(num_match.group(1).replace(",", ""))
        scale_word = num_match.group(2)
        if scale_word:
            return base_val * _SCALE_WORDS[scale_word.lower()]
        return base_val

    # Word number phrase ('thirty', 'five lakh', 'one crore')
    word_val = _words_to_float(cleaned)
    if word_val is not None:
        return word_val

    return None


def modal_strength(text: str | None) -> int:
    """
    Return the strongest modal / obligation level in the text:
      3 = obligation or prohibition (shall, must, agree to, shall not, must not, may not, cannot)
      2 = advisory (should, ought to)
      1 = permission (may, can, permitted to, has permission/right to)
      0 = no modal marker present
    """
    if text is None or not isinstance(text, str) or not text.strip():
        return 0
    if _OBLIGATION_OR_PROHIBITION_RE.search(text):
        return 3
    if _ADVISORY_RE.search(text):
        return 2
    if _PERMISSION_RE.search(text):
        return 1
    return 0


def negation_count(text: str | None) -> int:
    """
    Count explicit negation / negative-polarity tokens in the input text.
    """
    if text is None or not isinstance(text, str) or not text.strip():
        return 0
    return len(_NEGATION_RE.findall(text))


def _canonical_duration(value: float, unit: str) -> tuple[float, str]:
    """Normalize singular/plural duration units."""
    canon = _DURATION_UNIT_MAP.get(unit.lower().strip(), unit.lower().strip())
    return value, canon


def extract_facts(text: str | None) -> dict[str, Any]:
    """
    Extract normalized numbers, percentages, amounts, durations, dates,
    defined terms, modal strength, negation count, and critical legal terms.
    """
    empty: dict[str, Any] = {
        "numbers": [],
        "percentages": [],
        "amounts": [],
        "durations": [],
        "dates": [],
        "defined_terms": [],
        "modal_strength": 0,
        "negation_count": 0,
        "critical_terms": [],
    }
    if text is None or not isinstance(text, str) or not text.strip():
        return empty

    # Normalize parenthetical 'word (digit)' first so word+digit don't double-count differently
    def _replace_paren(match: re.Match[str]) -> str:
        word_part = match.group(1)
        digit_str = match.group(2)
        if _words_to_float(word_part) is not None:
            return digit_str
        return match.group(0)

    working = _PAREN_WORD_DIGIT_RE.sub(_replace_paren, text)

    dates: list[str] = []
    date_spans: list[tuple[int, int]] = []

    def _record_date(y: int, m: int, d: int, span: tuple[int, int]) -> None:
        if 1 <= m <= 12 and 1 <= d <= 31:
            iso = f"{y:04d}-{m:02d}-{d:02d}"
            if iso not in dates:
                dates.append(iso)
            date_spans.append(span)

    for m in _DATE_MONTH_FIRST_RE.finditer(working):
        _record_date(int(m.group(3)), _MONTH_MAP[m.group(1).lower()], int(m.group(2)), m.span())
    for m in _DATE_DAY_FIRST_RE.finditer(working):
        _record_date(int(m.group(3)), _MONTH_MAP[m.group(2).lower()], int(m.group(1)), m.span())
    for m in _DATE_ISO_RE.finditer(working):
        _record_date(int(m.group(1)), int(m.group(2)), int(m.group(3)), m.span())
    for m in _DATE_SLASH_RE.finditer(working):
        p1, p2, yr = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if yr < 100:
            yr += 2000
        month, day = (p2, p1) if p1 > 12 else (p1, p2)
        _record_date(yr, month, day, m.span())

    # Mask date spans when collecting generic numbers so dates don't bleed into non-date comparisons
    chars = list(working)
    for start, end in date_spans:
        for i in range(start, end):
            chars[i] = " "
    non_date_text = "".join(chars)

    percentages: list[float] = []
    for m in _PERCENT_RE.finditer(non_date_text):
        val = float(m.group(1).replace(",", ""))
        if val not in percentages:
            percentages.append(val)

    numbers: list[float] = []
    amounts: list[dict[str, Any]] = []
    numeric_chars = list(non_date_text)

    for m in _NUMERIC_SCALE_RE.finditer(non_date_text):
        prefix = m.group(1) or ""
        raw_num = m.group(2)
        scale_word = m.group(3)
        val = float(raw_num.replace(",", ""))
        if scale_word:
            val *= _SCALE_WORDS[scale_word.lower()]
        if val not in numbers:
            numbers.append(val)
        currency = _detect_currency(prefix)
        if currency:
            amounts.append({"value": val, "currency": currency})
        for i in range(m.start(), m.end()):
            numeric_chars[i] = " "

    remaining_text = "".join(numeric_chars)
    for m in _WORD_ONLY_NUMBER_RE.finditer(remaining_text):
        val = _words_to_float(m.group(1))
        if val is not None and val not in numbers:
            numbers.append(val)

    durations: list[tuple[float, str]] = []
    for m in _DURATION_RE.finditer(working):
        num_val = normalize_number(m.group(1))
        if num_val is not None:
            pair = _canonical_duration(num_val, m.group(2))
            if pair not in durations:
                durations.append(pair)

    defined_terms: list[str] = []
    for term in _DEFINED_QUOTED_RE.findall(text):
        cleaned_term = term.strip()
        if cleaned_term and cleaned_term not in defined_terms and not cleaned_term.isdigit():
            defined_terms.append(cleaned_term)

    text_lower = text.lower()
    critical_terms = [term for term in _CRITICAL_TERMS if term in text_lower]

    return {
        "numbers": numbers,
        "percentages": percentages,
        "amounts": amounts,
        "durations": durations,
        "dates": dates,
        "defined_terms": defined_terms,
        "modal_strength": modal_strength(text),
        "negation_count": negation_count(text),
        "critical_terms": critical_terms,
    }
