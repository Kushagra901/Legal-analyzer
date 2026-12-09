"""
Unit tests for Task 1.5 / Task 1.9: FaithfulnessService L1 adversarial pairs,
faithful control paraphrases, distinct-tier L2 judge, status cap rule, and L3 fail-open.
"""

from app.core.config import settings
from app.services.faithfulness_service import FaithfulnessService
from app.services.llm_service import LLMService


def test_l1_catches_adversarial_faults(monkeypatch):
    """L1 deterministic check must fail all injected numeric, modal, negation, and added-fact faults."""
    monkeypatch.setattr(settings, "FAITHFULNESS_JUDGE_ENABLED", False)
    svc = FaithfulnessService()

    # 1. Duration altered: 30 days -> 60 days
    r1 = svc.check_sentence_l1(
        "Either party may terminate upon 30 days written notice.",
        "Either side can terminate with 60 days written notice.",
    )
    assert r1["passed"] is False
    assert r1["facts_ok"] is False

    # 2. Modal + polarity flip: "shall not" explained as "may"
    r2 = svc.check_sentence_l1(
        "Recipient shall not assign this Agreement.",
        "Recipient may assign this Agreement.",
    )
    assert r2["passed"] is False
    assert r2["modal_ok"] is False
    assert r2["negation_ok"] is False

    # 3. Added monetary amount not present in source quote
    r3 = svc.check_sentence_l1(
        "Each party pays its own legal expenses.",
        "Each party pays up to $5,000 for its own legal expenses.",
    )
    assert r3["passed"] is False
    assert r3["facts_ok"] is False

    # 4. Dropped negation parity mismatch
    r4 = svc.check_sentence_l1(
        "Provider is not liable for indirect damages.",
        "Provider is liable for indirect damages.",
    )
    assert r4["passed"] is False
    assert r4["negation_ok"] is False

    # 5. Unlinked source quote fails L1
    r5 = svc.check_sentence_l1(
        "Any quote",
        "Any sentence",
        link_method="none",
    )
    assert r5["passed"] is False


def test_l1_clause_omission_penalty_for_unlimited_liability(monkeypatch):
    """Omitting critical term 'unlimited' reduces clause score by 0.05."""
    monkeypatch.setattr(settings, "FAITHFULNESS_JUDGE_ENABLED", False)
    svc = FaithfulnessService()

    clause_text = "Contractor's liability for data breaches shall be unlimited."
    res = svc.evaluate_explanation(
        clause_text=clause_text,
        sentences=[
            {
                "idx": 0,
                "text": "Contractor must cover all losses for data breaches.",
                "source_quote": clause_text,
                "link_method": "exact",
            }
        ],
        generator_tier="gemini",
    )
    assert "unlimited" in res["omitted_critical_terms"]
    assert res["faithfulness_score"] == 0.70  # 0.75 - 0.05
    assert res["judge_tier"] is None
    assert res["faithfulness_status"] == "needs_review"


def test_l1_passes_faithful_paraphrases_with_zero_false_positives(monkeypatch):
    """Equivalent number formats, obligation paraphrases, and prohibition paraphrases pass L1 cleanly."""
    monkeypatch.setattr(settings, "FAITHFULNESS_JUDGE_ENABLED", False)
    svc = FaithfulnessService()

    control_pairs = [
        (
            "Either party may end the Agreement on thirty (30) days written notice.",
            "Either side can stop the contract with 30 days written notice.",
        ),
        (
            "Liability is capped at Rs. 5,00,000 in aggregate.",
            "Responsibility is capped at 5 lakh total.",
        ),
        (
            "Vendor shall pay invoices within 15 days.",
            "Vendor must pay bills in 15 days.",
        ),
        (
            "Neither party may transfer rights under this contract.",
            "Both parties cannot assign contract rights.",
        ),
    ]
    for src_q, sent in control_pairs:
        res = svc.check_sentence_l1(src_q, sent)
        assert res["passed"] is True, f"False positive on {src_q!r} vs {sent!r}: {res}"


def test_l2_distinct_tier_judge_verifies_and_caps_when_unavailable(monkeypatch):
    """L2 runs on a non-generator tier and enforces status cap at needs_review when unavailable."""
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-gemini")
    monkeypatch.setattr(settings, "OLLAMA_BASE_URL", "")
    monkeypatch.setattr(settings, "FAITHFULNESS_JUDGE_ENABLED", True)
    monkeypatch.setattr(settings, "FAITHFULNESS_VERIFIED_MIN", 0.90)

    llm = LLMService()

    def fake_ollama_judge(prompt, base_url=None, timeout=120.0):
        return {
            "response": '{"results": [{"idx": 0, "verdict": "supported", "reason": "Matches source.", "omitted_critical_terms": []}]}'
        }

    monkeypatch.setattr(llm, "_execute_ollama_request", fake_ollama_judge)
    svc = FaithfulnessService(llm_service=llm)

    res_verified = svc.evaluate_explanation(
        clause_text="Vendor shall pay $1,000.",
        sentences=[
            {
                "idx": 0,
                "text": "Vendor must pay $1,000.",
                "source_quote": "Vendor shall pay $1,000.",
                "link_method": "exact",
            }
        ],
        generator_tier="gemini",
    )
    assert res_verified["judge_tier"] == "ollama"
    assert res_verified["faithfulness_score"] == 1.0
    assert res_verified["faithfulness_status"] == "verified"

    # When judge cannot run (disabled or only generator tier available), cap at needs_review even if threshold is low
    monkeypatch.setattr(settings, "FAITHFULNESS_JUDGE_ENABLED", False)
    monkeypatch.setattr(settings, "FAITHFULNESS_VERIFIED_MIN", 0.50)
    res_capped = svc.evaluate_explanation(
        clause_text="Vendor shall pay $1,000.",
        sentences=[
            {
                "idx": 0,
                "text": "Vendor must pay $1,000.",
                "source_quote": "Vendor shall pay $1,000.",
                "link_method": "exact",
            }
        ],
        generator_tier="gemini",
    )
    assert res_capped["judge_tier"] is None
    assert res_capped["faithfulness_score"] == 0.75
    assert res_capped["faithfulness_status"] == "needs_review"


def test_optional_l3_nli_fails_open_when_dependency_missing(monkeypatch):
    """Enabling NLI_CHECK_ENABLED without sentence_transformers fails open safely."""
    monkeypatch.setattr(settings, "FAITHFULNESS_JUDGE_ENABLED", False)
    monkeypatch.setattr(settings, "NLI_CHECK_ENABLED", True)
    svc = FaithfulnessService()
    res = svc.evaluate_explanation(
        clause_text="Vendor shall keep data secret.",
        sentences=[
            {
                "idx": 0,
                "text": "Vendor must protect data.",
                "source_quote": "Vendor shall keep data secret.",
                "link_method": "exact",
            }
        ],
        generator_tier="gemini",
    )
    assert res["faithfulness_score"] == 0.75
    assert res["faithfulness_status"] == "needs_review"
