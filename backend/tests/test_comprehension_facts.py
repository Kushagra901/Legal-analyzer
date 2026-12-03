"""
Unit tests for deterministic legal fact extraction (Task 1.3 / Plan Section 6.9).
"""

from app.services.fact_extraction import (
    extract_facts,
    modal_strength,
    negation_count,
    normalize_number,
)


def test_normalize_indian_and_western_number_formats():
    """Indian grouping, lakh/crore, currency symbols, and words normalize cleanly."""
    assert normalize_number("Rs. 5,00,000") == normalize_number("500000")
    assert normalize_number("Rs. 5,00,000") == 500000.0
    assert normalize_number("5 lakh") == 500000.0
    assert normalize_number("5 lakh") != normalize_number("50,000")
    assert normalize_number("1 crore") == 10_000_000.0
    assert normalize_number("INR 12,50,000") == 1_250_000.0
    assert normalize_number("$1,500.50") == 1500.50
    assert normalize_number("thirty (30)") == 30.0
    assert normalize_number("twenty-five") == 25.0


def test_normalize_number_handles_empty_and_invalid_inputs():
    """None, empty strings, and non-numeric strings return None without raising."""
    assert normalize_number(None) is None
    assert normalize_number("") is None
    assert normalize_number("   ") is None
    assert normalize_number("non-disclosure") is None


def test_modal_strength_and_negation_count():
    """Obligation, advisory, permission, and negation parity behave deterministically."""
    assert modal_strength("Provider shall maintain insurance.") == 3
    assert modal_strength("Provider must notify Client.") == 3
    assert modal_strength("The parties agree to submit disputes here.") == 3
    assert modal_strength("Neither party shall not waive rights.") == 3
    assert modal_strength("Neither party may assign rights.") == 3
    assert modal_strength("Parties should review annually.") == 2
    assert modal_strength("Either party may terminate.") == 1
    assert modal_strength("Either party has the permission to end the contract.") == 1
    assert modal_strength("They can end the contract for no reason.") == 1
    assert modal_strength("Agreement effective on execution.") == 0
    assert modal_strength(None) == 0
    assert modal_strength("") == 0

    assert negation_count("Recipient shall not disclose.") == 1
    assert negation_count("Either party may terminate.") == 0
    assert negation_count("No liability without prior written consent.") == 2
    assert negation_count(None) == 0
    assert negation_count("") == 0


def test_extract_facts_collects_durations_dates_percentages_amounts_and_terms():
    """extract_facts extracts durations, normalized dates, percentages, and critical terms."""
    text = (
        'On January 15, 2026 ("Agreement Date"), Vendor shall cap liability at Rs. 5,00,000 '
        "and give thirty (30) days written notice. Late fees accrue at 2.5 per cent; unlimited "
        "indemnity is irrevocable."
    )
    facts = extract_facts(text)

    assert "2026-01-15" in facts["dates"]
    assert 500000.0 in facts["numbers"]
    assert 30.0 in facts["numbers"]
    assert {"value": 500000.0, "currency": "INR"} in facts["amounts"]
    assert (30.0, "day") in facts["durations"]
    assert 2.5 in facts["percentages"]
    assert "Agreement Date" in facts["defined_terms"]
    assert facts["modal_strength"] == 3
    assert facts["negation_count"] == 0
    assert "unlimited" in facts["critical_terms"]
    assert "irrevocable" in facts["critical_terms"]


def test_extract_facts_handles_none_and_empty_string():
    """Empty and None inputs yield clean empty fact dictionaries."""
    for bad in (None, "", "   "):
        facts = extract_facts(bad)
        assert facts["numbers"] == []
        assert facts["durations"] == []
        assert facts["dates"] == []
        assert facts["modal_strength"] == 0
        assert facts["negation_count"] == 0
