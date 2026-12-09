"""
Unit and integration tests for Task 1.4: locate_span, lazy clause offsets,
SimplificationService caching, extractive rules fallback, and mocked LLM chain.
"""

import uuid

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.core.database import Base
from app.models.database_models import Clause, ClauseExplanation, Document, ExtractedText, User
from app.services.faithfulness_service import FaithfulnessService
from app.services.llm_service import LLMService
from app.services.simplification_service import SimplificationService, ensure_clause_offsets, locate_span

engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base.metadata.create_all(bind=engine)


@pytest.fixture(autouse=True)
def clean_db():
    db = TestingSessionLocal()
    db.query(ClauseExplanation).delete()
    db.query(Clause).delete()
    db.query(ExtractedText).delete()
    db.query(Document).delete()
    db.query(User).delete()
    db.commit()
    db.close()


def _seed_clause(doc_text: str, clause_text: str) -> tuple[uuid.UUID, uuid.UUID]:
    db = TestingSessionLocal()
    user_id = uuid.uuid4()
    doc_id = uuid.uuid4()
    clause_id = uuid.uuid4()
    db.add(User(id=user_id, email="user@example.com", role="user"))
    db.add(Document(id=doc_id, user_id=user_id, filename="contract.pdf", status="completed"))
    db.add(ExtractedText(id=uuid.uuid4(), document_id=doc_id, content=doc_text, method="native"))
    db.add(
        Clause(
            id=clause_id,
            document_id=doc_id,
            clause_type="Termination",
            clause_text=clause_text,
            category="Termination For Convenience",
            confidence_score=0.95,
        )
    )
    db.commit()
    db.close()
    return doc_id, clause_id


def test_locate_span_exact_normalized_fuzzy_and_none():
    """locate_span supports exact, normalized whitespace/quotes, fuzzy OCR drift, and none."""
    src = '1. Term. Either party may terminate upon "thirty (30) days"\u2014written notice to the other side.'
    s, e, m = locate_span(src, "Either party may terminate")
    assert m == "exact"
    assert src[s:e] == "Either party may terminate"

    # Normalized whitespace and curly quotes/em-dash
    src_norm = 'Either party may\n   terminate upon \u201cthirty (30) days\u201d \u2014 written notice.'
    s2, e2, m2 = locate_span(src_norm, 'may terminate upon "thirty (30) days" - written notice.')
    assert m2 == "normalized"
    assert s2 is not None and e2 is not None
    assert "thirty (30) days" in src_norm[s2:e2]

    # Fuzzy (1-2 typo chars at >= 90 ratio)
    s3, e3, m3 = locate_span(src, "Either party may termnate upon")
    assert m3 == "fuzzy"
    assert s3 is not None and e3 is not None

    # Unmatched and empty inputs
    assert locate_span(src, "This text does not appear anywhere in the document") == (None, None, "none")
    assert locate_span("", "abc") == (None, None, "none")
    assert locate_span(src, None) == (None, None, "none")


def test_explain_clause_caches_and_populates_lazy_offsets(monkeypatch):
    """Second explain_clause call hits source_hash cache without invoking LLM again."""
    doc_text = (
        "PREAMBLE.\n\nEither party may terminate this Agreement upon thirty (30) days prior written notice. "
        "All confidentiality duties survive."
    )
    clause_text = "Either party may terminate this Agreement upon thirty (30) days prior written notice."
    _, clause_id = _seed_clause(doc_text, clause_text)

    calls = {"gen": 0, "judge": 0}
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.setattr(settings, "OLLAMA_BASE_URL", "")
    monkeypatch.setattr(settings, "FAITHFULNESS_JUDGE_ENABLED", True)

    llm = LLMService()

    def fake_gemini(system_instruction, user_content, response_schema, api_key):
        calls["gen"] += 1
        return {
            "sentences": [
                {
                    "text": "Either side can end the contract by giving 30 days' written notice.",
                    "source_quote": "Either party may terminate this Agreement upon thirty (30) days prior written notice.",
                }
            ],
            "glossary": [{"term": "Agreement", "meaning": "This legally binding contract."}],
        }

    def fake_ollama(prompt, base_url=None, timeout=120.0):
        calls["judge"] += 1
        return {
            "response": '{"results": [{"idx": 0, "verdict": "supported", "reason": "Accurate", "omitted_critical_terms": []}]}'
        }

    monkeypatch.setattr(llm, "_call_gemini", fake_gemini)
    monkeypatch.setattr(llm, "_execute_ollama_request", fake_ollama)

    svc = SimplificationService(llm_service=llm, faithfulness_service=FaithfulnessService(llm_service=llm))
    db = TestingSessionLocal()
    clause = db.query(Clause).filter(Clause.id == clause_id).first()

    first = svc.explain_clause(db, clause)
    assert getattr(first, "_cached", None) is False
    assert first.generator_tier == "gemini"
    assert first.judge_tier == "ollama"
    assert first.faithfulness_status == "verified"
    assert clause.start_char is not None and clause.end_char is not None
    assert clause.offset_confidence == "exact"
    assert doc_text[clause.start_char : clause.end_char] == clause_text
    assert first.sentences[0]["link_method"] == "exact"
    assert doc_text[first.sentences[0]["source_start"] : first.sentences[0]["source_end"]] == clause_text
    assert calls["gen"] == 1
    assert calls["judge"] == 1

    # Second call -> cache hit
    second = svc.explain_clause(db, clause)
    assert getattr(second, "_cached", None) is True
    assert calls["gen"] == 1
    assert calls["judge"] == 1

    # force=True bypasses cache
    third = svc.explain_clause(db, clause, force=True)
    assert getattr(third, "_cached", None) is False
    assert calls["gen"] == 2
    db.close()


def test_explain_clause_rules_tier_returns_extractive_unverified(monkeypatch):
    """When all LLM tiers are unavailable, rules tier returns verbatim extractive unverified output."""
    doc_text = "Header text. Liability shall not exceed $50,000. End text."
    clause_text = "Liability shall not exceed $50,000."
    _, clause_id = _seed_clause(doc_text, clause_text)

    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "")
    monkeypatch.setattr(settings, "OLLAMA_BASE_URL", "")

    svc = SimplificationService()
    db = TestingSessionLocal()
    clause = db.query(Clause).filter(Clause.id == clause_id).first()

    out = svc.explain_clause(db, clause)
    assert out.generator_tier == "rules"
    assert out.judge_tier is None
    assert out.faithfulness_status == "unverified"
    assert out.sentences[0]["text"] == clause_text
    assert out.sentences[0]["link_method"] == "exact"
    db.close()


def test_ensure_clause_offsets_marks_unknown_when_missing():
    """Clauses not found in document text receive offset_confidence='unknown'."""
    _, clause_id = _seed_clause("Completely different contract body text.", "Unmatched missing provision text")
    db = TestingSessionLocal()
    clause = db.query(Clause).filter(Clause.id == clause_id).first()
    ensure_clause_offsets(db, clause, "Completely different contract body text.")
    assert clause.start_char is None
    assert clause.end_char is None
    assert clause.offset_confidence == "unknown"
    db.close()
