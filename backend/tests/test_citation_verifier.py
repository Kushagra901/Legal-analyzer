"""
Unit and API integration tests for Task 3.1 CitationVerifierService & flagged chat verification.
"""

from __future__ import annotations

import uuid
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.auth import get_current_user
from app.core.config import settings
from app.core.database import Base, get_db
from app.main import app
from app.models.database_models import AuditLog, ChatMessage, Document, DocumentChunk, ExtractedText, User
from app.services.citation_verifier_service import ABSTENTION_MESSAGE, CitationVerifierService, split_claims
from app.services.embedding_service import EmbeddingService
from app.services.llm_service import LLMService


@pytest.fixture()
def chat_verify_client(monkeypatch):
    """Isolated SQLite :memory: TestClient fixture for flagged chat verification tests."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = TestingSession()

    user = User(id=uuid.uuid4(), email="verifier-owner@example.com", role="user")
    doc = Document(id=uuid.uuid4(), user_id=user.id, filename="msa.pdf", status="completed")
    chunk_text = "Either party may terminate this Agreement upon 30 days prior written notice."
    ext = ExtractedText(id=uuid.uuid4(), document_id=doc.id, content=chunk_text, method="native")
    db.add_all([user, doc, ext])
    db.commit()

    embed_svc = EmbeddingService(api_key="")
    chunk = DocumentChunk(
        id=uuid.uuid4(),
        document_id=doc.id,
        chunk_index=0,
        chunk_text=chunk_text,
        embedding=embed_svc._generate_fallback_embedding(chunk_text),
    )
    db.add(chunk)
    db.commit()

    def _override_db():
        try:
            yield db
        finally:
            pass

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user] = lambda: user

    try:
        monkeypatch.setattr(settings, "GEMINI_API_KEY", "")
        with TestClient(app) as client:
            yield client, db, doc, chunk
    finally:
        app.dependency_overrides.clear()
        db.close()
        engine.dispose()


def test_split_claims_skips_hedges_and_disclaimer():
    """Verify claim splitting keeps decimals/section numbers and strips disclaimer/hedges."""
    text = (
        "Based on the provided document context. "
        "Under Section 8.2, late fees accrue at 2.5% per month. "
        "This AI response assists document review and is not legal advice."
    )
    claims = split_claims(text)
    assert claims == [
        "Under Section 8.2, late fees accrue at 2.5% per month.",
    ]


def test_verifier_supported_citation_keeps_citation_and_full_grounding(monkeypatch):
    """With mocked distinct-tier L2 judge returning supported, citation stays verified."""
    llm = LLMService()
    monkeypatch.setattr(llm, "anthropic_api_key", "")
    monkeypatch.setattr(llm, "gemini_api_key", "fake-gem")

    def fake_ollama(prompt, base_url=None, timeout=120.0):
        return {
            "response": '{"results": [{"idx": 0, "verdict": "supported", "reason": "Exact term match.", "omitted_critical_terms": []}]}'
        }

    monkeypatch.setattr(llm, "_execute_ollama_request", fake_ollama)

    verifier = CitationVerifierService(llm_service=llm)
    res = verifier.verify_chat_answer(
        answer="Either party may terminate this Agreement upon 30 days prior written notice.",
        citations=[{"clause_type": "Termination", "snippet": "30 days prior written notice", "chunk_id": "c-1"}],
        chunks=[{"chunk_id": "c-1", "chunk_index": 0, "chunk_text": "Either party may terminate this Agreement upon 30 days prior written notice."}],
        generator_tier="gemini",
    )
    assert res["abstained"] is False
    assert res["grounding_score"] == 1.0
    assert len(res["citations"]) == 1
    assert res["citations"][0]["verdict"] == "verified"
    assert res["citations"][0]["dropped"] is False
    assert res["judge_tier"] == "ollama"


def test_verifier_wrong_number_and_party_swap_marked_unsupported_and_dropped():
    """L1 catches number mismatch and directional party swap even without calling L2 judge."""
    verifier = CitationVerifierService(llm_service=LLMService())
    res_num = verifier.verify_chat_answer(
        answer="Either party may terminate upon 60 days written notice.",
        citations=[{"clause_type": "Termination", "snippet": "30 days written notice", "chunk_id": "c-1"}],
        chunks=[{"chunk_id": "c-1", "chunk_index": 0, "chunk_text": "Either party may terminate upon 30 days written notice."}],
        use_l2_judge=False,
    )
    assert res_num["abstained"] is True
    assert res_num["answer"] == ABSTENTION_MESSAGE
    assert res_num["citations"] == []
    assert res_num["grounding_score"] == 0.0
    assert res_num["stored_citations"][0]["verdict"] == "unsupported"
    assert res_num["stored_citations"][0]["dropped"] is True

    res_party = verifier.verify_chat_answer(
        answer="Customer shall indemnify Vendor for all third-party claims.",
        citations=[{"clause_type": "Indemnity", "snippet": "Vendor shall indemnify Customer", "chunk_id": "c-2"}],
        chunks=[{"chunk_id": "c-2", "chunk_index": 0, "chunk_text": "Vendor shall indemnify Customer for all third-party claims."}],
        use_l2_judge=False,
    )
    assert res_party["abstained"] is True
    assert res_party["stored_citations"][0]["verdict"] == "unsupported"
    assert res_party["stored_citations"][0]["dropped"] is True


def test_verifier_empty_citations_and_malformed_l2_payload_handled_cleanly(monkeypatch):
    """Empty citation list yields abstention; malformed L2 JSON fails open to L1 safely."""
    llm = LLMService()
    monkeypatch.setattr(llm, "anthropic_api_key", "")
    monkeypatch.setattr(llm, "gemini_api_key", "fake-gem")
    monkeypatch.setattr(llm, "_execute_ollama_request", lambda *a, **kw: {"response": "not json"})

    verifier = CitationVerifierService(llm_service=llm)
    res_empty = verifier.verify_chat_answer(
        answer="The governing law is Delaware.",
        citations=[],
        chunks=[{"chunk_id": "c-1", "chunk_index": 0, "chunk_text": "Governed by Delaware law."}],
    )
    assert res_empty["abstained"] is True
    assert res_empty["answer"] == ABSTENTION_MESSAGE

    res_bad_judge = verifier.verify_chat_answer(
        answer="Either party may terminate upon 30 days notice.",
        citations=[{"clause_type": "Termination", "snippet": "Either party may terminate upon 30 days notice", "chunk_id": "c-1"}],
        chunks=[{"chunk_id": "c-1", "chunk_index": 0, "chunk_text": "Either party may terminate upon 30 days notice."}],
        generator_tier="gemini",
    )
    assert res_bad_judge["judge_tier"] is None
    assert res_bad_judge["citations"][0]["verdict"] == "verified"


def test_verifier_mixed_claims_and_partial_support_grounding(monkeypatch):
    """One verified + one partial claim yields grounding_score=0.5 and keeps both citations."""
    llm = LLMService()
    monkeypatch.setattr(llm, "anthropic_api_key", "")
    monkeypatch.setattr(llm, "gemini_api_key", "fake-gem")
    monkeypatch.setattr(
        llm,
        "_execute_ollama_request",
        lambda *a, **kw: {
            "response": (
                '{"results": ['
                '{"idx": 0, "verdict": "supported", "reason": "Supported", "omitted_critical_terms": []}, '
                '{"idx": 1, "verdict": "partial", "reason": "Misses exception", "omitted_critical_terms": []}'
                "]}"
            )
        },
    )

    verifier = CitationVerifierService(llm_service=llm)
    res = verifier.verify_chat_answer(
        answer="Payment is due within 30 days. Late balances carry fees.",
        citations=[
            {"clause_type": "Payment", "snippet": "Payment is due within 30 days", "chunk_id": "c-1"},
            {"clause_type": "Late Fee", "snippet": "Late balances carry fees after grace period", "chunk_id": "c-2"},
        ],
        chunks=[
            {"chunk_id": "c-1", "chunk_index": 0, "chunk_text": "Payment is due within 30 days of invoice."},
            {"chunk_id": "c-2", "chunk_index": 1, "chunk_text": "Late balances carry fees after a 10-day grace period."},
        ],
        generator_tier="gemini",
    )
    assert res["abstained"] is False
    assert res["grounding_score"] == 0.5
    verdicts = {c["clause_type"]: c["verdict"] for c in res["citations"]}
    assert verdicts == {"Payment": "verified", "Late Fee": "weak"}


def test_chat_endpoint_citation_verify_flag_off_and_on(chat_verify_client, monkeypatch):
    """Flag-off leaves chat response unchanged; flag-on filters unsupported & persists dropped=True."""
    client, db, doc, chunk = chat_verify_client

    # 1. Flag off -> unchanged behavior even if citation number is wrong
    monkeypatch.setattr(settings, "CITATION_VERIFY_ENABLED", False)
    fake_bad_resp = {
        "answer": "Notice requires 90 days written notice.",
        "citations": [{"clause_type": "Termination", "snippet": "30 days prior written notice", "chunk_id": str(chunk.id)}],
        "confidence": "HIGH",
        "disclaimer": "This AI response assists document review and is not legal advice.",
    }
    with patch("app.api.v1.routers.documents.chat.ChatService.answer_question_with_chunks", return_value=fake_bad_resp):
        resp_off = client.post(f"/api/v1/documents/{doc.id}/chat", json={"question": "Notice period?"})
    assert resp_off.status_code == 200
    body_off = resp_off.json()
    assert body_off["answer"] == "Notice requires 90 days written notice."
    assert body_off["grounding_score"] is None
    assert len(body_off["citations"]) == 1
    assert body_off["citations"][0]["verdict"] is None

    # 2. Flag on -> wrong number becomes unsupported, dropped in DB, abstention returned
    monkeypatch.setattr(settings, "CITATION_VERIFY_ENABLED", True)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "")
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "")
    monkeypatch.setattr(settings, "OLLAMA_BASE_URL", "")
    with patch(
        "app.services.llm_service.LLMService._call_gemini",
        return_value=fake_bad_resp,
    ):
        monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-gem")
        resp_on = client.post(f"/api/v1/documents/{doc.id}/chat", json={"question": "Notice period?"})
    assert resp_on.status_code == 200
    body_on = resp_on.json()
    assert body_on["answer"] == ABSTENTION_MESSAGE
    assert body_on["citations"] == []
    assert body_on["confidence"] == "LOW"
    assert body_on["grounding_score"] == 0.0

    # Persisted DB row keeps dropped=True in citations JSON and audit log recorded
    assistant_rows = (
        db.query(ChatMessage)
        .filter(ChatMessage.document_id == doc.id, ChatMessage.role == "assistant")
        .order_by(ChatMessage.created_at.asc())
        .all()
    )
    assert len(assistant_rows) == 2
    latest_assistant = assistant_rows[-1]
    assert latest_assistant.grounding_score == 0.0
    assert latest_assistant.citations[0]["dropped"] is True
    assert latest_assistant.citations[0]["verdict"] == "unsupported"
    assert db.query(AuditLog).filter(AuditLog.document_id == doc.id).count() >= 2

    # History hides dropped citations while keeping grounding_score
    hist = client.get(f"/api/v1/documents/{doc.id}/chat/history")
    assert hist.status_code == 200
    assert hist.json()[-1]["citations"] == []
    assert hist.json()[-1]["grounding_score"] == 0.0
