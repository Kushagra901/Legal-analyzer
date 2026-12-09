"""
Flag-off backward compatibility and flag-on switching tests for chat retrieval.
Proves RETRIEVAL_MODE='dense' produces identical chat source_chunks and behavior.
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
from app.models.database_models import Document, DocumentChunk, ExtractedText, User
from app.services.chat_service import ChatService
from app.services.embedding_service import EmbeddingService


@pytest.fixture()
def chat_flag_client():
    """Isolated client/DB fixture for RETRIEVAL_MODE chat flag tests."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = TestingSession()

    user = User(id=uuid.uuid4(), email="flagtester@example.com", role="user")
    doc = Document(id=uuid.uuid4(), user_id=user.id, filename="contract.pdf", status="completed")
    text_body = (
        "Article 1 Services. Vendor shall deliver analytics software.\n\n"
        "Article 2 Termination. Either party may terminate on 45 days written notice.\n\n"
        "Article 3 Governing Law. Governed by the laws of California."
    )
    ext = ExtractedText(id=uuid.uuid4(), document_id=doc.id, content=text_body, method="native")
    db.add_all([user, doc, ext])
    db.commit()

    embed_svc = EmbeddingService(api_key="")
    chunks = [
        "Article 1 Services. Vendor shall deliver analytics software.",
        "Article 2 Termination. Either party may terminate on 45 days written notice.",
        "Article 3 Governing Law. Governed by the laws of California.",
    ]
    for idx, txt in enumerate(chunks):
        db.add(
            DocumentChunk(
                id=uuid.uuid4(),
                document_id=doc.id,
                chunk_index=idx,
                chunk_text=txt,
                embedding=embed_svc._generate_fallback_embedding(txt),
            )
        )
    db.commit()

    def _override_db():
        try:
            yield db
        finally:
            pass

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user] = lambda: user

    try:
        with patch.object(settings, "GEMINI_API_KEY", ""), TestClient(app) as client:
            yield client, db, doc
    finally:
        app.dependency_overrides.clear()
        db.close()
        engine.dispose()


def test_chat_retrieval_mode_default_dense_matches_direct_embedding_search(chat_flag_client):
    """Default RETRIEVAL_MODE='dense' returns exact same chunks & similarity scores as before."""
    assert settings.RETRIEVAL_MODE == "dense"
    client, db, doc = chat_flag_client
    question = "How many days notice are required for termination?"

    direct_pairs = EmbeddingService(api_key="").search_similar_chunks(
        document_id=doc.id,
        query_text=question,
        db=db,
        top_k=5,
    )
    expected_ids = [str(c.id) for c, _ in direct_pairs]
    expected_scores = [round(score, 4) for _, score in direct_pairs]

    mock_answer = {
        "answer": "45 days written notice is required.",
        "citations": [{"clause_type": "Article 2", "snippet": "45 days written notice"}],
        "confidence": "HIGH",
        "disclaimer": "This AI response assists document review and is not legal advice.",
    }
    with patch.object(ChatService, "answer_question_with_chunks", return_value=mock_answer):
        resp = client.post(f"/api/v1/documents/{doc.id}/chat", json={"question": question})

    assert resp.status_code == 200
    payload = resp.json()
    assert [sc["chunk_id"] for sc in payload["source_chunks"]] == expected_ids
    assert [sc["similarity"] for sc in payload["source_chunks"]] == expected_scores


def test_chat_retrieval_mode_hybrid_returns_keyword_match_first(chat_flag_client, monkeypatch):
    """Enabling RETRIEVAL_MODE='hybrid' switches retrieval cleanly without breaking schema."""
    client, _db, doc = chat_flag_client
    monkeypatch.setattr(settings, "RETRIEVAL_MODE", "hybrid")

    mock_answer = {
        "answer": "45 days written notice.",
        "citations": [{"clause_type": "Termination", "snippet": "45 days written notice"}],
        "confidence": "HIGH",
        "disclaimer": "This AI response assists document review and is not legal advice.",
    }
    with patch.object(ChatService, "answer_question_with_chunks", return_value=mock_answer):
        resp = client.post(
            f"/api/v1/documents/{doc.id}/chat",
            json={"question": "45 days written notice termination"},
        )

    assert resp.status_code == 200
    payload = resp.json()
    assert len(payload["source_chunks"]) > 0
    assert "45 days written notice" in payload["source_chunks"][0]["chunk_text"]
