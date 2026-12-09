"""
Unit and API tests for Task 3.3 ReadabilityService & GET /documents/{id}/readability.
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
from app.models.database_models import Clause, Document, ExtractedText, User
from app.services.llm_service import LLMService
from app.services.readability_service import APPROX_READABILITY_NOTE, ENGLISH_ONLY_NOTE, compute_readability
from app.services.simplification_service import SimplificationService


@pytest.fixture()
def readability_client():
    """Isolated SQLite :memory: TestClient fixture for readability tests."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = TestingSession()

    user = User(id=uuid.uuid4(), email="reader@example.com", role="user")
    doc = Document(id=uuid.uuid4(), user_id=user.id, filename="contract.pdf", status="completed")
    dense_clause = (
        "Notwithstanding any provision contained herein to the contrary, the Indemnifying Party "
        "shall indemnify, defend, and hold harmless the Indemnified Party from and against all "
        "extraordinary liabilities, damages, penalties, and reasonable attorneys' disbursements."
    )
    ext = ExtractedText(id=uuid.uuid4(), document_id=doc.id, content=dense_clause, method="native")
    clause = Clause(
        id=uuid.uuid4(),
        document_id=doc.id,
        clause_type="Indemnification",
        clause_text=dense_clause,
        category="Indemnification",
        confidence_score=0.95,
    )
    db.add_all([user, doc, ext, clause])
    db.commit()

    def _override_db():
        try:
            yield db
        finally:
            pass

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user] = lambda: user

    try:
        with TestClient(app) as client:
            yield client, db, doc, clause
    finally:
        app.dependency_overrides.clear()
        db.close()
        engine.dispose()


def test_compute_readability_legal_vs_plain_and_edge_cases():
    """Dense legalese yields a higher grade than plain text; empty & non-English fail safely."""
    dense = (
        "Notwithstanding anything to the contrary contained herein, the Licensee shall not "
        "assign, sublicense, delegate, or encumber its rights without prior written authorization."
    )
    plain = "You cannot transfer this contract to someone else unless we agree in writing."

    dense_m = compute_readability(dense, language="en")
    plain_m = compute_readability(plain, language="en")

    assert dense_m.flesch_kincaid_grade is not None
    assert plain_m.flesch_kincaid_grade is not None
    assert dense_m.flesch_kincaid_grade > plain_m.flesch_kincaid_grade
    assert dense_m.reading_ease is not None and plain_m.reading_ease is not None
    assert plain_m.reading_ease > dense_m.reading_ease
    assert dense_m.avg_sentence_length is not None and dense_m.avg_sentence_length > 5
    assert dense_m.note == APPROX_READABILITY_NOTE

    empty_m = compute_readability("", language="en")
    none_m = compute_readability(None, language="en")
    assert empty_m.flesch_kincaid_grade is None
    assert none_m.word_count == 0

    non_en = compute_readability("Hola mundo contractual.", language="es")
    assert non_en.flesch_kincaid_grade is None
    assert non_en.note == ENGLISH_ONLY_NOTE


def test_explain_populates_reading_grades_and_readability_endpoint(readability_client, monkeypatch):
    """explain_clause stores reading_grade_* columns and GET /readability aggregates document/clauses."""
    client, db, doc, clause = readability_client
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-gem")
    monkeypatch.setattr(settings, "OLLAMA_BASE_URL", "")
    monkeypatch.setattr(settings, "FAITHFULNESS_JUDGE_ENABLED", False)

    # Before explanation exists, document has source_grade but explained_grade=None
    pre_resp = client.get(f"/api/v1/documents/{doc.id}/readability")
    assert pre_resp.status_code == 200
    pre_data = pre_resp.json()
    assert pre_data["document"]["source_grade"] is not None
    assert pre_data["document"]["explained_grade"] is None
    assert len(pre_data["clauses"]) == 1

    plain_sentence = "One side pays back legal costs and losses for the other side."
    with patch.object(
        LLMService,
        "_call_gemini",
        return_value={
            "sentences": [
                {
                    "text": plain_sentence,
                    "source_quote": clause.clause_text,
                }
            ],
            "glossary": [],
        },
    ):
        svc = SimplificationService()
        exp = svc.explain_clause(db, clause, language="en", force=True)

    assert exp.reading_grade_source is not None
    assert exp.reading_grade_explained is not None
    assert exp.reading_grade_source > exp.reading_grade_explained

    post_resp = client.get(f"/api/v1/documents/{doc.id}/readability")
    assert post_resp.status_code == 200
    post_data = post_resp.json()
    assert post_data["document"]["source_grade"] == pytest.approx(exp.reading_grade_source, abs=0.05)
    assert post_data["document"]["explained_grade"] == pytest.approx(exp.reading_grade_explained, abs=0.05)
    assert post_data["document"]["reading_ease_explained"] is not None
    assert "English text only" in post_data["document"]["note"]
    assert post_data["clauses"][0]["clause_id"] == str(clause.id)

    # Empty clauses edge case
    empty_doc = Document(id=uuid.uuid4(), user_id=doc.user_id, filename="empty.pdf", status="completed")
    db.add(empty_doc)
    db.commit()
    empty_resp = client.get(f"/api/v1/documents/{empty_doc.id}/readability")
    assert empty_resp.status_code == 200
    assert empty_resp.json()["clauses"] == []
    assert empty_resp.json()["document"]["source_grade"] is None
