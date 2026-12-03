"""
Integration tests for Task 1.6 / 1.9 comprehension router endpoints:
happy paths, 422 validation, rate limits, audit log persistence, outline generation,
cascade deletion, and backwards compatibility of existing document endpoints.
"""

import uuid
from unittest.mock import patch

import pytest
from fastapi import Depends, Request
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.auth import get_current_user
from app.core.config import settings
from app.core.database import Base, get_db
from app.core.limiter import limiter
from app.main import app
from app.models.database_models import (
    AuditLog,
    AutomationRun,
    Clause,
    ClauseExplanation,
    Document,
    ExplanationFeedback,
    ExtractedText,
    Organization,
    RiskFlag,
    User,
)
from app.services.llm_service import LLMService

engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)


@event.listens_for(engine, "connect")
def _enable_sqlite_fks(dbapi_conn, connection_record):
    cursor = dbapi_conn.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base.metadata.create_all(bind=engine)

USER_ID = uuid.UUID("00000000-0000-0000-0000-000000000000")


def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


def override_get_current_user(request: Request, db: Session = Depends(override_get_db)):
    org = db.query(Organization).filter(Organization.id == USER_ID).first()
    if not org:
        org = Organization(id=USER_ID, name="Test Org", plan="free")
        db.add(org)
        db.commit()
    user = db.query(User).filter(User.id == USER_ID).first()
    if not user:
        user = User(id=USER_ID, org_id=USER_ID, email="owner@example.com", role="user")
        db.add(user)
        db.commit()
    return user


client = TestClient(app)


@pytest.fixture(autouse=True)
def isolate_env():
    old_db = app.dependency_overrides.get(get_db)
    old_user = app.dependency_overrides.get(get_current_user)
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = override_get_current_user

    if getattr(limiter, "_storage", None) is not None and hasattr(limiter._storage, "reset"):
        limiter._storage.reset()

    db = TestingSessionLocal()
    db.query(ExplanationFeedback).delete()
    db.query(ClauseExplanation).delete()
    db.query(AuditLog).delete()
    db.query(AutomationRun).delete()
    db.query(RiskFlag).delete()
    db.query(Clause).delete()
    db.query(ExtractedText).delete()
    db.query(Document).delete()
    db.commit()
    db.close()

    yield

    if old_db is not None:
        app.dependency_overrides[get_db] = old_db
    else:
        app.dependency_overrides.pop(get_db, None)

    if old_user is not None:
        app.dependency_overrides[get_current_user] = old_user
    else:
        app.dependency_overrides.pop(get_current_user, None)


def _seed_doc_with_clause() -> tuple[uuid.UUID, uuid.UUID]:
    db = TestingSessionLocal()
    org = db.query(Organization).filter(Organization.id == USER_ID).first()
    if not org:
        db.add(Organization(id=USER_ID, name="Test Org", plan="free"))
        db.commit()
    user = db.query(User).filter(User.id == USER_ID).first()
    if not user:
        db.add(User(id=USER_ID, org_id=USER_ID, email="owner@example.com", role="user"))
        db.commit()

    doc_id = uuid.uuid4()
    clause_id = uuid.uuid4()
    clause_text = "Either party may terminate this Agreement upon 30 days prior written notice."
    doc_text = f"Section 1. Intro.\n\nSection 2. {clause_text}\n\nSection 3. End."
    db.add(Document(id=doc_id, user_id=USER_ID, filename="nda.pdf", status="completed", safety_score=80, risk_level="LOW"))
    db.flush()
    db.add(ExtractedText(id=uuid.uuid4(), document_id=doc_id, content=doc_text, method="native"))
    db.add(
        Clause(
            id=clause_id,
            document_id=doc_id,
            clause_type="Termination",
            clause_text=clause_text,
            category="Termination For Convenience",
            confidence_score=0.92,
        )
    )
    db.flush()
    db.add(RiskFlag(id=uuid.uuid4(), clause_id=clause_id, severity="MEDIUM", explanation="Unilateral risk."))
    db.commit()
    db.close()
    return doc_id, clause_id


def test_explain_get_feedback_outline_and_cascade_delete(monkeypatch):
    """Happy-path lifecycle across explain, list, get, feedback, outline, and cascade delete."""
    doc_id, clause_id = _seed_doc_with_clause()
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-gemini")
    monkeypatch.setattr(settings, "OLLAMA_BASE_URL", "")
    monkeypatch.setattr(settings, "FAITHFULNESS_JUDGE_ENABLED", True)

    with (
        patch.object(
            LLMService,
            "_call_gemini",
            return_value={
                "sentences": [
                    {
                        "text": "Either side can end the contract with 30 days written notice.",
                        "source_quote": "Either party may terminate this Agreement upon 30 days prior written notice.",
                    }
                ],
                "glossary": [{"term": "Agreement", "meaning": "This contract."}],
            },
        ),
        patch.object(
            LLMService,
            "_execute_ollama_request",
            return_value={
                "response": '{"results": [{"idx": 0, "verdict": "supported", "reason": "Matches source.", "omitted_critical_terms": []}]}'
            },
        ),
    ):
        # Outline before explanation exists uses category fallback
        outline_before = client.get(f"/api/v1/documents/{doc_id}/outline")
        assert outline_before.status_code == 200
        assert outline_before.json()["sections"][0]["explanation_status"] == "none"
        assert outline_before.json()["sections"][0]["summary"] == "Termination For Convenience"

        # GET missing explanation returns 404
        missing_exp = client.get(f"/api/v1/documents/{doc_id}/clauses/{clause_id}/explanation")
        assert missing_exp.status_code == 404

        # Explain clause
        exp_resp = client.post(f"/api/v1/documents/{doc_id}/clauses/{clause_id}/explain")
        assert exp_resp.status_code == 200
        body = exp_resp.json()
        assert body["clause_id"] == str(clause_id)
        assert body["faithfulness_status"] == "verified"
        assert body["cached"] is False
        assert body["disclaimer"]
        assert body["sentences"][0]["link_method"] == "exact"

        # Second call returns cached=True
        cached_resp = client.post(f"/api/v1/documents/{doc_id}/clauses/{clause_id}/explain")
        assert cached_resp.status_code == 200
        assert cached_resp.json()["cached"] is True

        # List explanations and single GET return saved explanation
        list_resp = client.get(f"/api/v1/documents/{doc_id}/explanations")
        assert list_resp.status_code == 200
        assert len(list_resp.json()["items"]) == 1

        get_resp = client.get(f"/api/v1/documents/{doc_id}/clauses/{clause_id}/explanation")
        assert get_resp.status_code == 200
        assert get_resp.json()["explanation_id"] == body["explanation_id"]

        # Submit feedback
        fb_resp = client.post(
            f"/api/v1/documents/{doc_id}/clauses/{clause_id}/explanation/feedback",
            json={"helpful": True, "comment": "Very clear"},
        )
        assert fb_resp.status_code == 201
        assert fb_resp.json() == {"status": "recorded"}

        # Outline after explanation uses first verified sentence
        outline_after = client.get(f"/api/v1/documents/{doc_id}/outline")
        assert outline_after.status_code == 200
        sec = outline_after.json()["sections"][0]
        assert sec["explanation_status"] == "verified"
        assert sec["severity"] == "medium"
        assert "30 days" in sec["summary"]

        # Existing GET /api/v1/documents/{doc_id} still works unchanged
        doc_resp = client.get(f"/api/v1/documents/{doc_id}")
        assert doc_resp.status_code == 200
        assert doc_resp.json()["document_id"] == str(doc_id)

    # Audit logs written for explain and feedback
    db = TestingSessionLocal()
    actions = [row.action for row in db.query(AuditLog).filter(AuditLog.document_id == doc_id).all()]
    assert any(a.startswith("clause_explained:") for a in actions)
    assert any(a.startswith("explanation_feedback:") for a in actions)

    # Cascade delete document removes ClauseExplanation and ExplanationFeedback
    db.query(Document).filter(Document.id == doc_id).delete(synchronize_session=False)
    db.commit()
    assert db.query(ClauseExplanation).filter(ClauseExplanation.document_id == doc_id).count() == 0
    assert db.query(ExplanationFeedback).count() == 0
    db.close()


def test_bad_language_and_feedback_validation():
    """Unsupported language returns 422 and overly long comment returns 422."""
    doc_id, clause_id = _seed_doc_with_clause()

    bad_lang = client.post(f"/api/v1/documents/{doc_id}/clauses/{clause_id}/explain?language=fr")
    assert bad_lang.status_code == 422

    bad_fb = client.post(
        f"/api/v1/documents/{doc_id}/clauses/{clause_id}/explanation/feedback",
        json={"helpful": False, "comment": "x" * 501},
    )
    assert bad_fb.status_code == 422


def test_explain_rate_limit_enforced(monkeypatch):
    """Rate limit on /explain rejects the 11th call within one minute with 429."""
    doc_id, clause_id = _seed_doc_with_clause()
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "")
    monkeypatch.setattr(settings, "OLLAMA_BASE_URL", "")
    monkeypatch.setattr(limiter, "enabled", True)

    statuses = [client.post(f"/api/v1/documents/{doc_id}/clauses/{clause_id}/explain").status_code for _ in range(11)]
    assert statuses[:10] == [200] * 10
    assert statuses[10] == 429
