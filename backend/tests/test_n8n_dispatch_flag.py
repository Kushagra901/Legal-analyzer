"""
Tests for Task 0.3: single primary upload dispatch with N8N_ENABLED flag (default False)
and n8n_workflow.json secret/link hygiene.
"""

import io
import json
import uuid
from pathlib import Path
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
from app.models import AuditLog, Document, ExtractedText, Organization, User

engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base.metadata.create_all(bind=engine)

USER_UUID = uuid.UUID("00000000-0000-0000-0000-000000000000")


def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


def override_get_current_user(request: Request, db: Session = Depends(override_get_db)):
    org = db.query(Organization).filter(Organization.id == USER_UUID).first()
    if not org:
        org = Organization(id=USER_UUID, name="Test Org", plan="free")
        db.add(org)
        db.commit()
    user = db.query(User).filter(User.id == USER_UUID).first()
    if not user:
        user = User(id=USER_UUID, org_id=USER_UUID, email="test@example.com", role="user")
        db.add(user)
        db.commit()
    return user


client = TestClient(app)


@pytest.fixture(autouse=True)
def setup_and_teardown():
    """Isolate database state and restore FastAPI dependency overrides."""
    old_db = app.dependency_overrides.get(get_db)
    old_user = app.dependency_overrides.get(get_current_user)
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = override_get_current_user

    db = TestingSessionLocal()
    db.query(AuditLog).delete()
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


def test_n8n_enabled_defaults_to_false():
    """Verify N8N_ENABLED defaults to False in Settings configuration."""
    assert Settings(_env_file=None).N8N_ENABLED is False
    assert settings.N8N_ENABLED is False


def test_upload_with_n8n_disabled_does_not_call_webhook(monkeypatch):
    """When N8N_ENABLED is False, upload_document must skip trigger_n8n_webhook."""
    monkeypatch.setattr(settings, "N8N_ENABLED", False)
    monkeypatch.setattr(settings, "CELERY_BROKER_URL", "redis://127.0.0.1:1/0")

    with (
        patch("app.services.storage_service.StorageService.upload_file", return_value="documents/test.pdf"),
        patch(
            "app.services.ocr_service.OCRService.process_document",
            return_value=("Mutual NDA governed by Delaware law.", "native", 1.0),
        ),
        patch("app.api.v1.routers.documents.trigger_n8n_webhook") as mock_webhook,
        patch("app.workers.tasks.execute_document_analysis") as mock_worker,
    ):
        response = client.post(
            "/api/v1/documents",
            files={"file": ("flag_off.pdf", io.BytesIO(b"%PDF-1.4 sample"), "application/pdf")},
            headers={"Authorization": "Bearer test-token"},
        )

    assert response.status_code == 200
    assert mock_webhook.call_count == 0
    assert mock_worker.call_count == 1


def test_upload_with_n8n_enabled_triggers_webhook(monkeypatch):
    """When N8N_ENABLED is True, upload_document dispatches trigger_n8n_webhook once."""
    monkeypatch.setattr(settings, "N8N_ENABLED", True)
    monkeypatch.setattr(settings, "CELERY_BROKER_URL", "redis://127.0.0.1:1/0")

    with (
        patch("app.services.storage_service.StorageService.upload_file", return_value="documents/test.pdf"),
        patch(
            "app.services.ocr_service.OCRService.process_document",
            return_value=("Mutual NDA governed by Delaware law.", "native", 1.0),
        ),
        patch("app.api.v1.routers.documents.trigger_n8n_webhook") as mock_webhook,
        patch("app.workers.tasks.execute_document_analysis"),
    ):
        response = client.post(
            "/api/v1/documents",
            files={"file": ("flag_on.pdf", io.BytesIO(b"%PDF-1.4 sample"), "application/pdf")},
            headers={"Authorization": "Bearer test-token"},
        )

    assert response.status_code == 200
    data = response.json()
    mock_webhook.assert_called_once_with(data["document_id"], "flag_on.pdf", "test@example.com")


def test_n8n_workflow_json_document_link_and_resend_env():
    """Verify n8n_workflow.json uses /documents/ link path and $env.RESEND_API_KEY."""
    workflow_path = Path(__file__).resolve().parent.parent.parent / "n8n_workflow.json"
    raw_content = workflow_path.read_text(encoding="utf-8")
    data = json.loads(raw_content)

    assert isinstance(data.get("nodes"), list)
    assert "re_placeholder_key" not in raw_content
    assert "$env.RESEND_API_KEY" in raw_content
    assert "/dashboard/documents/" not in raw_content
    assert "/documents/{{ $json.document_id }}" in raw_content
