"""Security and operational hardening tests for StorageService, CRUD routes, and EmbeddingService."""

import io
import uuid
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.auth import get_current_user
from app.core.config import settings
from app.core.database import Base, get_db
from app.main import app
from app.models import (
    ChatMessage,
    DeepExtraction,
    Document,
    DocumentChunk,
    Organization,
    User,
)
from app.services.embedding_service import EmbeddingService
from app.services.storage_service import StorageService

engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base.metadata.create_all(bind=engine)

USER_ID = uuid.UUID("11111111-1111-1111-1111-111111111111")
ORG_ID = uuid.UUID("00000000-0000-0000-0000-000000000000")


def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


def override_get_user():
    return User(id=USER_ID, org_id=ORG_ID, email="hardening@example.com", role="user")


@pytest.fixture(autouse=True)
def reset_db():
    old_db = app.dependency_overrides.get(get_db)
    old_user = app.dependency_overrides.get(get_current_user)
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = override_get_user

    db = TestingSessionLocal()
    db.query(ChatMessage).delete()
    db.query(DeepExtraction).delete()
    db.query(DocumentChunk).delete()
    db.query(Document).delete()
    db.query(User).delete()
    db.query(Organization).delete()
    db.add(Organization(id=ORG_ID, name="Hardening Org", plan="free"))
    db.add(User(id=USER_ID, org_id=ORG_ID, email="hardening@example.com", role="user"))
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


def test_storage_service_signed_url_and_delete():
    with (
        patch("app.services.storage_service.settings.SUPABASE_URL", "https://example.supabase.co"),
        patch("app.services.storage_service.settings.SUPABASE_SERVICE_ROLE_KEY", "service-key"),
        patch("app.services.storage_service.create_client") as mock_create_client,
    ):
        mock_client = MagicMock()
        mock_client.storage.list_buckets.return_value = [MagicMock(name="documents")]
        mock_client.storage.from_().create_signed_url.return_value = {
            "signedURL": "https://example.supabase.co/storage/v1/object/sign/documents/reports/1/review.pdf?token=abc"
        }
        mock_create_client.return_value = mock_client

        svc = StorageService()
        signed = svc.get_signed_url("documents/reports/1/review.pdf", expires_in=600)
        assert "sign/documents/reports/1/review.pdf" in signed
        mock_client.storage.from_().create_signed_url.assert_called_with("reports/1/review.pdf", 600)

        deleted = svc.delete_file("documents/folder/contract.pdf")
        assert deleted is True
        mock_client.storage.from_().remove.assert_called_with(["folder/contract.pdf"])


def test_documents_no_trailing_slash_no_307_redirect():
    client = TestClient(app)
    res_list = client.get("/api/v1/documents", follow_redirects=False)
    assert res_list.status_code == 200


def test_upload_and_delete_cleans_storage_and_child_tables(monkeypatch):
    monkeypatch.setattr(settings, "CELERY_BROKER_URL", "redis://redis-broker.internal:6380/0")
    client = TestClient(app)

    with (
        patch("app.services.storage_service.StorageService.upload_file", return_value="documents/abc/nda.pdf"),
        patch("app.services.storage_service.StorageService.delete_file") as mock_delete_file,
        patch("app.services.ocr_service.OCRService.process_document", return_value=("Sample NDA contract text.", "native", 1.0)),
        patch("app.api.v1.routers.documents.trigger_n8n_webhook"),
        patch("app.workers.tasks.execute_document_analysis"),
    ):
        upload_res = client.post(
            "/api/v1/documents",
            files={"file": ("nda.pdf", io.BytesIO(b"%PDF-1.4 content"), "application/pdf")},
        )
        assert upload_res.status_code == 200
        doc_id = upload_res.json()["document_id"]

        db = TestingSessionLocal()
        doc_uuid = uuid.UUID(doc_id)
        doc = db.query(Document).filter(Document.id == doc_uuid).first()
        assert doc.storage_path == "documents/abc/nda.pdf"

        # Seed DocumentChunk, ChatMessage, and DeepExtraction to confirm delete cascades cleanly on SQLite
        db.add(DocumentChunk(id=uuid.uuid4(), document_id=doc_uuid, chunk_text="chunk 0", chunk_index=0))
        db.add(ChatMessage(id=uuid.uuid4(), document_id=doc_uuid, user_id=USER_ID, conversation_id=uuid.uuid4(), role="user", content="hi"))
        db.add(DeepExtraction(id=uuid.uuid4(), document_id=doc_uuid))
        db.commit()
        db.close()

        del_res = client.delete(f"/api/v1/documents/{doc_id}")
        assert del_res.status_code == 200
        assert mock_delete_file.call_count == 3
        called_paths = [c.args[0] for c in mock_delete_file.call_args_list]
        assert "documents/abc/nda.pdf" in called_paths
        assert f"reports/{doc_id}/review_memorandum.pdf" in called_paths
        assert f"reports/{doc_id}/review_memorandum.docx" in called_paths

        db = TestingSessionLocal()
        assert db.query(DocumentChunk).filter(DocumentChunk.document_id == doc_uuid).count() == 0
        assert db.query(ChatMessage).filter(ChatMessage.document_id == doc_uuid).count() == 0
        assert db.query(DeepExtraction).filter(DeepExtraction.document_id == doc_uuid).count() == 0
        db.close()


def test_embedding_service_sends_api_key_in_header_not_query_string():
    svc = EmbeddingService(api_key="secret-gemini-key")
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"embeddings": [{"values": [0.1] * 768}]}

    with patch("httpx.Client") as mock_client_cls:
        mock_client = MagicMock()
        mock_client.__enter__.return_value = mock_client
        mock_client.post.return_value = mock_resp
        mock_client_cls.return_value = mock_client

        svc._call_gemini_batch_api(["Clause excerpt"])
        call_args = mock_client.post.call_args
        called_url = call_args.args[0]
        called_headers = call_args.kwargs.get("headers", {})
        assert "?key=" not in called_url
        assert "secret-gemini-key" not in called_url
        assert called_headers.get("x-goog-api-key") == "secret-gemini-key"
