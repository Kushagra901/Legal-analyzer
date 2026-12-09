"""Tests verifying Task 0.6 removes /ocr fake success and Sample contract text fallback."""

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

USER_ID = uuid.UUID("44444444-4444-4444-4444-444444444444")


def _override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


def _override_get_user():
    return User(id=USER_ID, org_id=USER_ID, email="stubs@example.com", role="user")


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


def test_ocr_stub_returns_501_and_missing_text_returns_400():
    """Verify /ocr returns 501 and /analyze + /agent-analyze return 400 when extracted text is missing."""
    db = TestingSessionLocal()
    doc_id = uuid.uuid4()
    db.add(Document(id=doc_id, user_id=USER_ID, filename="no_text.pdf", status="uploaded"))
    db.commit()
    db.close()

    client = TestClient(app)

    ocr_res = client.post(f"/api/v1/documents/{doc_id}/ocr")
    assert ocr_res.status_code == 501
    assert "not implemented" in ocr_res.json()["detail"].lower()

    analyze_res = client.post(f"/api/v1/documents/{doc_id}/analyze")
    assert analyze_res.status_code == 400
    assert "extracted text" in analyze_res.json()["detail"].lower()

    agent_res = client.post(f"/api/v1/documents/{doc_id}/agent-analyze")
    assert agent_res.status_code == 400
    assert "extracted text" in agent_res.json()["detail"].lower()
