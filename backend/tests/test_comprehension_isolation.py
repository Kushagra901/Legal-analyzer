"""
Tenant isolation tests for all Phase 1 comprehension endpoints (Section 13.1 & 16.1).
"""

import uuid

import pytest
from fastapi import Depends, Request
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.auth import get_current_user
from app.core.config import settings
from app.core.database import Base, get_db
from app.main import app
from app.models.database_models import (
    ChatMessage,
    Clause,
    ClauseExplanation,
    Document,
    DocumentChunk,
    ExtractedText,
    Organization,
    User,
)

engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base.metadata.create_all(bind=engine)

OWNER_ID = uuid.UUID("11111111-1111-1111-1111-111111111111")
OTHER_USER_ID = uuid.UUID("22222222-2222-2222-2222-222222222222")
_active_user = {"id": OTHER_USER_ID, "role": "user", "email": "other@example.com"}


def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


def override_get_current_user(request: Request, db: Session = Depends(override_get_db)):
    user_id = _active_user["id"]
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        user = User(id=user_id, email=_active_user["email"], role=_active_user["role"])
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
    db.query(ChatMessage).delete()
    db.query(DocumentChunk).delete()
    db.query(Clause).delete()
    db.query(ExtractedText).delete()
    db.query(Document).delete()
    db.query(User).delete()
    db.query(Organization).delete()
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


def test_cross_tenant_user_blocked_from_all_comprehension_endpoints():
    """A non-owner user gets HTTP 403 across all 7 comprehension endpoints; owner gets allowed access."""
    db = TestingSessionLocal()
    db.add(User(id=OWNER_ID, email="owner@example.com", role="user"))
    db.add(User(id=OTHER_USER_ID, email="other@example.com", role="user"))
    doc_id = uuid.uuid4()
    clause_id = uuid.uuid4()
    db.add(Document(id=doc_id, user_id=OWNER_ID, filename="secret.pdf", status="completed"))
    db.add(ExtractedText(id=uuid.uuid4(), document_id=doc_id, content="Clause text", method="native"))
    db.add(Clause(id=clause_id, document_id=doc_id, clause_type="NDA", clause_text="Clause text", category="Parties"))
    db.commit()
    db.close()

    _active_user.update({"id": OTHER_USER_ID, "role": "user", "email": "other@example.com"})
    checks = [
        client.post(f"/api/v1/documents/{doc_id}/clauses/{clause_id}/explain"),
        client.post(f"/api/v1/documents/{doc_id}/simplify"),
        client.get(f"/api/v1/documents/{doc_id}/simplify/status"),
        client.get(f"/api/v1/documents/{doc_id}/explanations"),
        client.get(f"/api/v1/documents/{doc_id}/clauses/{clause_id}/explanation"),
        client.post(
            f"/api/v1/documents/{doc_id}/clauses/{clause_id}/explanation/feedback",
            json={"helpful": True},
        ),
        client.get(f"/api/v1/documents/{doc_id}/outline"),
        client.get(f"/api/v1/documents/{doc_id}/readability"),
    ]
    for resp in checks:
        assert resp.status_code == 403

    _active_user.update({"id": OWNER_ID, "role": "user", "email": "owner@example.com"})
    assert client.get(f"/api/v1/documents/{doc_id}/outline").status_code == 200
    assert client.get(f"/api/v1/documents/{doc_id}/readability").status_code == 200


def test_phase2_endpoints_enforce_isolation_and_admin_rbac(monkeypatch):
    """Chat across retrieval modes blocks non-owners; /admin/llm-stats requires admin role."""
    admin_id = uuid.UUID("33333333-3333-3333-3333-333333333333")
    db = TestingSessionLocal()
    db.add(User(id=OWNER_ID, email="owner@example.com", role="user"))
    db.add(User(id=OTHER_USER_ID, email="other@example.com", role="user"))
    db.add(User(id=admin_id, email="admin@example.com", role="admin"))
    doc_id = uuid.uuid4()
    db.add(Document(id=doc_id, user_id=OWNER_ID, filename="secret.pdf", status="completed"))
    db.add(ExtractedText(id=uuid.uuid4(), document_id=doc_id, content="Confidential term.", method="native"))
    db.add(DocumentChunk(id=uuid.uuid4(), document_id=doc_id, chunk_index=0, chunk_text="Confidential term."))
    db.commit()
    db.close()

    # Non-owner user blocked from chat even with hybrid retrieval active
    _active_user.update({"id": OTHER_USER_ID, "role": "user", "email": "other@example.com"})
    monkeypatch.setattr(settings, "RETRIEVAL_MODE", "hybrid")
    assert (
        client.post(f"/api/v1/documents/{doc_id}/chat", json={"question": "Confidential?"}).status_code
        == 403
    )

    # Regular owner blocked from /admin/llm-stats & /admin/explanation-feedback-summary (403); admin succeeds (200)
    _active_user.update({"id": OWNER_ID, "role": "user", "email": "owner@example.com"})
    assert client.get("/api/v1/admin/llm-stats?days=7").status_code == 403
    assert client.get("/api/v1/admin/explanation-feedback-summary").status_code == 403

    _active_user.update({"id": admin_id, "role": "admin", "email": "admin@example.com"})
    assert client.get("/api/v1/admin/llm-stats?days=7").status_code == 200
    fb_sum = client.get("/api/v1/admin/explanation-feedback-summary")
    assert fb_sum.status_code == 200
    assert fb_sum.json() == {"total": 0, "helpful": 0, "not_helpful": 0}
