"""
Tests for Task 1.7 / 1.9: batch simplification worker idempotency, severity filtering,
SIMPLIFY_ON_UPLOAD default False flag, HTTP 409 conflict on concurrent dispatch, and progress tracking.
"""

import uuid
from unittest.mock import patch

import pytest
from fastapi import Depends, Request
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.auth import get_current_user
from app.core.config import Settings, settings
from app.core.database import Base, get_db
from app.main import app
from app.models.database_models import (
    AuditLog,
    AutomationRun,
    Clause,
    ClauseExplanation,
    Document,
    ExtractedText,
    Organization,
    RiskFlag,
    User,
)
from app.services.llm_service import LLMService
from app.workers.comprehension_tasks import SIMPLIFY_WORKFLOW_NAME, execute_document_simplification

engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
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
        db.add(Organization(id=USER_ID, name="Test Org", plan="free"))
        db.commit()
    user = db.query(User).filter(User.id == USER_ID).first()
    if not user:
        user = User(id=USER_ID, org_id=USER_ID, email="worker@example.com", role="user")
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

    db = TestingSessionLocal()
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


def _seed_doc_with_mixed_severities() -> uuid.UUID:
    db = TestingSessionLocal()
    if not db.query(Organization).filter(Organization.id == USER_ID).first():
        db.add(Organization(id=USER_ID, name="Test Org", plan="free"))
    if not db.query(User).filter(User.id == USER_ID).first():
        db.add(User(id=USER_ID, org_id=USER_ID, email="worker@example.com", role="user"))

    doc_id = uuid.uuid4()
    c_high = uuid.uuid4()
    c_med = uuid.uuid4()
    c_low = uuid.uuid4()
    db.add(Document(id=doc_id, user_id=USER_ID, filename="msa.pdf", status="completed"))
    db.add(
        ExtractedText(
            id=uuid.uuid4(),
            document_id=doc_id,
            content="High liability clause. Medium notice clause. Low boiler clause.",
            method="native",
        )
    )
    db.add(Clause(id=c_high, document_id=doc_id, clause_type="Liability", clause_text="High liability clause.", category="Uncapped Liability"))
    db.add(RiskFlag(id=uuid.uuid4(), clause_id=c_high, severity="HIGH", explanation="High risk."))
    db.add(Clause(id=c_med, document_id=doc_id, clause_type="Notice", clause_text="Medium notice clause.", category="Termination For Convenience"))
    db.add(RiskFlag(id=uuid.uuid4(), clause_id=c_med, severity="MEDIUM", explanation="Medium risk."))
    db.add(Clause(id=c_low, document_id=doc_id, clause_type="Boilerplate", clause_text="Low boiler clause.", category="Governing Law"))
    db.add(RiskFlag(id=uuid.uuid4(), clause_id=c_low, severity="LOW", explanation="Low risk."))
    db.commit()
    db.close()
    return doc_id


def test_simplify_on_upload_defaults_to_false():
    """Verify SIMPLIFY_ON_UPLOAD defaults to False."""
    assert Settings(_env_file=None).SIMPLIFY_ON_UPLOAD is False
    assert settings.SIMPLIFY_ON_UPLOAD is False


def test_worker_explains_medium_and_high_only_and_guards_running(monkeypatch):
    """Worker explains MEDIUM/HIGH clauses, skips LOW, and ignores concurrent running dispatch."""
    doc_id = _seed_doc_with_mixed_severities()
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "")
    monkeypatch.setattr(settings, "OLLAMA_BASE_URL", "")
    monkeypatch.setattr(settings, "CELERY_BROKER_URL", "redis://127.0.0.1:1/0")
    monkeypatch.setattr("app.workers.comprehension_tasks.SessionLocal", TestingSessionLocal)

    # Idle status before running
    idle_resp = client.get(f"/api/v1/documents/{doc_id}/simplify/status")
    assert idle_resp.status_code == 200
    assert idle_resp.json() == {"state": "idle", "done": 0, "total": 2}

    # Trigger /simplify -> executes background fallback synchronously under TestClient
    trigger_resp = client.post(f"/api/v1/documents/{doc_id}/simplify")
    assert trigger_resp.status_code == 202
    assert trigger_resp.json()["state"] == "queued"
    assert trigger_resp.json()["total"] == 2

    status_after = client.get(f"/api/v1/documents/{doc_id}/simplify/status")
    assert status_after.status_code == 200
    assert status_after.json() == {"state": "completed", "done": 2, "total": 2}

    # Verify concurrent running guard skips LLM calls and HTTP /simplify returns 409
    db = TestingSessionLocal()
    run = db.query(AutomationRun).filter(
        AutomationRun.document_id == doc_id,
        AutomationRun.workflow_name == SIMPLIFY_WORKFLOW_NAME,
    ).first()
    run.status = "running"
    db.commit()
    db.close()

    with patch.object(LLMService, "_call_gemini") as mock_gemini:
        execute_document_simplification(str(doc_id), session_factory=TestingSessionLocal)
    assert mock_gemini.call_count == 0

    conflict_resp = client.post(f"/api/v1/documents/{doc_id}/simplify")
    assert conflict_resp.status_code == 409
