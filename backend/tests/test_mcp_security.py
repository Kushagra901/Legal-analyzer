"""Security and tenant isolation tests for the MCP server endpoint and handlers."""

import json
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.auth import get_current_user
from app.core.config import settings
from app.core.database import Base, get_db
from app.main import app
from app.models import AuditLog, Clause, Document, ExtractedText, Organization, RiskFlag, User

engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base.metadata.create_all(bind=engine)

USER_A_ID = uuid.UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
USER_B_ID = uuid.UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
ORG_ID = uuid.UUID("00000000-0000-0000-0000-000000000000")


def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture(autouse=True)
def reset_mcp_db():
    old_db = app.dependency_overrides.get(get_db)
    old_user = app.dependency_overrides.get(get_current_user)
    app.dependency_overrides[get_db] = override_get_db

    db = TestingSessionLocal()
    db.query(AuditLog).delete()
    db.query(RiskFlag).delete()
    db.query(Clause).delete()
    db.query(ExtractedText).delete()
    db.query(Document).delete()
    db.query(User).delete()
    db.query(Organization).delete()

    db.add(Organization(id=ORG_ID, name="MCP Org", plan="free"))
    db.add(User(id=USER_A_ID, org_id=ORG_ID, email="usera@example.com", role="user"))
    db.add(User(id=USER_B_ID, org_id=ORG_ID, email="userb@example.com", role="user"))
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


def test_mcp_requires_authentication():
    app.dependency_overrides.pop(get_current_user, None)
    client = TestClient(app)
    res = client.post(
        "/mcp/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    )
    assert res.status_code == 401


def test_mcp_tenant_isolation_and_real_handlers(monkeypatch):
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "")
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "")

    db = TestingSessionLocal()
    doc_a_id = uuid.uuid4()
    doc_b_id = uuid.uuid4()

    db.add(Document(id=doc_a_id, user_id=USER_A_ID, filename="tenant_a_nda.pdf", status="completed", safety_score=85, risk_level="LOW"))
    db.add(Document(id=doc_b_id, user_id=USER_B_ID, filename="tenant_b_secret.pdf", status="completed", safety_score=40, risk_level="HIGH"))
    db.add(
        ExtractedText(
            id=uuid.uuid4(),
            document_id=doc_a_id,
            content="Mutual Confidentiality Agreement governed by New York law for 2 years.",
            method="native",
        )
    )
    clause_a = Clause(id=uuid.uuid4(), document_id=doc_a_id, clause_type="Indemnification", clause_text="Tenant A indemnification text")
    clause_b = Clause(id=uuid.uuid4(), document_id=doc_b_id, clause_type="Indemnification", clause_text="Tenant B indemnification secret")
    db.add_all([clause_a, clause_b])
    db.flush()
    db.add(RiskFlag(id=uuid.uuid4(), clause_id=clause_a.id, severity="HIGH", explanation="Tenant A risk"))
    db.add(RiskFlag(id=uuid.uuid4(), clause_id=clause_b.id, severity="HIGH", explanation="Tenant B risk"))
    db.add(AuditLog(id=uuid.uuid4(), document_id=doc_a_id, action="Document uploaded"))
    db.commit()
    db.close()

    # Authenticate as User A
    app.dependency_overrides[get_current_user] = lambda: User(
        id=USER_A_ID, org_id=ORG_ID, email="usera@example.com", role="user"
    )
    client = TestClient(app)

    # 1. search_documents returns only Tenant A's document
    res_docs = client.post(
        "/mcp/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "search_documents", "arguments": {}}},
    )
    assert res_docs.status_code == 200
    payload = json.loads(res_docs.json()["result"]["content"][0]["text"])
    assert [r["id"] for r in payload["results"]] == [str(doc_a_id)]

    # 2. Cross-tenant document access denied
    res_b = client.post(
        "/mcp/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "get_document_analysis", "arguments": {"document_id": str(doc_b_id)}},
        },
    )
    assert res_b.status_code == 200
    assert res_b.json()["result"]["isError"] is True
    assert "Access denied" in res_b.json()["result"]["content"][0]["text"]

    # 3. Invalid document UUID returns clean error without crashing
    res_bad_id = client.post(
        "/mcp/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "get_document_analysis", "arguments": {"document_id": "not-a-uuid"}},
        },
    )
    assert res_bad_id.json()["result"]["isError"] is True

    # 4. search_clauses filters by severity and tenant ownership
    res_clauses = client.post(
        "/mcp/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "search_clauses", "arguments": {"query": "indemnification", "severity_filter": "HIGH"}},
        },
    )
    clause_payload = json.loads(res_clauses.json()["result"]["content"][0]["text"])
    assert len(clause_payload["results"]) == 1
    assert clause_payload["results"][0]["document_id"] == str(doc_a_id)

    # 5. get_audit_trail succeeds without AuditLog.user_id AttributeError
    res_audit = client.post(
        "/mcp/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "get_audit_trail", "arguments": {"document_id": str(doc_a_id)}},
        },
    )
    audit_payload = json.loads(res_audit.json()["result"]["content"][0]["text"])
    assert len(audit_payload["audit_trail"]) == 1
    assert audit_payload["audit_trail"][0]["action"] == "Document uploaded"

    # 6. check_compliance invokes ComplianceService for authorized doc
    res_comp = client.post(
        "/mcp/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {"name": "check_compliance", "arguments": {"document_id": str(doc_a_id), "rule_set": "standard_nda"}},
        },
    )
    comp_payload = json.loads(res_comp.json()["result"]["content"][0]["text"])
    assert comp_payload["document_id"] == str(doc_a_id)
    assert comp_payload["status"] in ("PASS", "FAIL")

    # 7. Admin via X-Internal-Token sees both tenants
    app.dependency_overrides.pop(get_current_user, None)
    res_admin = client.post(
        "/mcp/mcp",
        headers={"X-Internal-Token": settings.INTERNAL_SERVICE_TOKEN},
        json={"jsonrpc": "2.0", "id": 7, "method": "resources/read", "params": {"uri": "legal://documents"}},
    )
    assert res_admin.status_code == 200
    admin_docs = json.loads(res_admin.json()["result"]["contents"][0]["text"])
    assert len(admin_docs["results"]) == 2
