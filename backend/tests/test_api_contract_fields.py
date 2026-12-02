"""Regression tests asserting frontend/backend API contract fields (Phase 0 Task 0.1)."""

import json
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.auth import get_current_user
from app.core.database import Base, get_db
from app.main import app
from app.models import Clause, ComplianceCheck, Document, ExtractedText, RiskFlag, User

engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base.metadata.create_all(bind=engine)

USER_ID = uuid.UUID("11111111-1111-1111-1111-111111111111")


def _override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


def _override_get_user():
    return User(id=USER_ID, org_id=USER_ID, email="contract@example.com", role="user")


@pytest.fixture(autouse=True)
def _setup_db():
    old_db = app.dependency_overrides.get(get_db)
    old_user = app.dependency_overrides.get(get_current_user)
    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_current_user] = _override_get_user

    db = TestingSessionLocal()
    db.query(ComplianceCheck).delete()
    db.query(RiskFlag).delete()
    db.query(Clause).delete()
    db.query(ExtractedText).delete()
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


def test_list_and_detail_contract_fields_present():
    """Verify GET /documents exposes safety_score/risk_level and GET /documents/{id} exposes severity/compliance_violations."""
    db = TestingSessionLocal()
    doc_id = uuid.uuid4()
    doc = Document(
        id=doc_id,
        user_id=USER_ID,
        filename="contract_fields.pdf",
        status="completed",
        safety_score=64,
        risk_level="HIGH",
        summary="Indemnification exposes uncapped liability.",
    )
    db.add(doc)
    db.add(
        ExtractedText(
            id=uuid.uuid4(),
            document_id=doc_id,
            content="Provider shall indemnify Client without limitation.",
            method="native",
        )
    )
    clause = Clause(
        id=uuid.uuid4(),
        document_id=doc_id,
        clause_type="Indemnification",
        clause_text="Provider shall indemnify Client without limitation.",
        category="Liability & Risk",
    )
    db.add(clause)
    db.flush()
    db.add(
        RiskFlag(
            id=uuid.uuid4(),
            clause_id=clause.id,
            severity="HIGH",
            explanation="Uncapped indemnification obligation.",
        )
    )
    db.add(
        ComplianceCheck(
            id=uuid.uuid4(),
            document_id=doc_id,
            rule_set="standard_nda",
            result=json.dumps(["Missing liability cap"]),
        )
    )
    db.commit()
    db.close()

    client = TestClient(app)

    list_res = client.get("/api/v1/documents")
    assert list_res.status_code == 200
    items = list_res.json()["items"]
    assert len(items) == 1
    assert items[0]["document_id"] == str(doc_id)
    assert items[0]["safety_score"] == 64
    assert items[0]["risk_level"] == "HIGH"

    detail_res = client.get(f"/api/v1/documents/{doc_id}")
    assert detail_res.status_code == 200
    analysis = detail_res.json()["analysis"]
    assert analysis["compliance_violations"] == ["Missing liability cap"]
    assert len(analysis["clauses"]) == 1
    assert analysis["clauses"][0]["severity"] == "HIGH"
