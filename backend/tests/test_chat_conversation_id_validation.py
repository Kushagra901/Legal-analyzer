"""Validation tests for malformed conversation_id handling in document chat (Phase 0 Task 0.4)."""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.auth import get_current_user
from app.core.database import Base, get_db
from app.main import app
from app.models import Document, User

engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base.metadata.create_all(bind=engine)

USER_ID = uuid.UUID("33333333-3333-3333-3333-333333333333")


def _override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


def _override_get_user():
    return User(id=USER_ID, org_id=USER_ID, email="chatval@example.com", role="user")


@pytest.fixture(autouse=True)
def _setup_db():
    old_db = app.dependency_overrides.get(get_db)
    old_user = app.dependency_overrides.get(get_current_user)
    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_current_user] = _override_get_user

    db = TestingSessionLocal()
    db.query(Document).delete()
    db.commit()
    db.close()

    yield

    if old_db:
        app.dependency_overrides[get_db] = old_db
    else:
        app.dependency_overrides.pop(get_db, None)
    if old_user:
        app.dependency_overrides[get_current_user] = old_user
    else:
        app.dependency_overrides.pop(get_current_user, None)


def test_malformed_conversation_id_returns_clean_400():
    """Verify POST /chat with a non-UUID conversation_id returns 400 with a plain message."""
    db = TestingSessionLocal()
    doc_id = uuid.uuid4()
    db.add(Document(id=doc_id, user_id=USER_ID, filename="chat_nda.pdf", status="completed"))
    db.commit()
    db.close()

    client = TestClient(app)
    res = client.post(
        f"/api/v1/documents/{doc_id}/chat",
        json={"question": "What is the governing law?", "conversation_id": "not-a-valid-uuid"},
    )
    assert res.status_code in (400, 422)
    assert "Invalid conversation_id" in res.json()["detail"]
