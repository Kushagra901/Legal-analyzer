"""Real database integration tests for DataQualityService (Phase 0 Task 0.2)."""

import uuid

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.models import Clause, Document, ExtractedText, RiskFlag, User
from app.services.data_quality_service import DataQualityService

engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base.metadata.create_all(bind=engine)


@pytest.fixture(autouse=True)
def reset_dq_tables():
    db = TestingSessionLocal()
    db.query(RiskFlag).delete()
    db.query(Clause).delete()
    db.query(ExtractedText).delete()
    db.query(Document).delete()
    db.query(User).delete()
    db.commit()
    db.close()
    yield


def test_real_data_quality_checks_against_orm_schema():
    db = TestingSessionLocal()
    user_id = uuid.uuid4()
    doc_id = uuid.uuid4()
    db.add(User(id=user_id, email="dq@example.com", role="user"))
    db.add(
        Document(
            id=doc_id,
            user_id=user_id,
            filename="dq_contract.pdf",
            status="completed",
            safety_score=80,
            risk_level="LOW",
        )
    )
    db.add(
        ExtractedText(
            id=uuid.uuid4(),
            document_id=doc_id,
            content="This Master Services Agreement establishes clear obligations for both contracting parties over twenty-four months.",
            method="native",
        )
    )
    norm_val = 1.0 / (768 ** 0.5)
    clause = Clause(
        id=uuid.uuid4(),
        document_id=doc_id,
        clause_type="Term",
        clause_text="Term shall continue for twenty-four months.",
        confidence_score=0.92,
        embedding=[norm_val] * 768,
    )
    db.add(clause)
    db.flush()
    db.add(RiskFlag(id=uuid.uuid4(), clause_id=clause.id, severity="LOW", explanation="Standard term"))
    db.commit()

    svc = DataQualityService()
    results = svc.run_full_quality_check(doc_id, db)
    assert [r.status for r in results] == ["pass", "pass", "pass", "pass"]

    report = svc.generate_quality_report(db)
    assert report["status"] == "completed"
    assert report["metrics"]["total_documents_checked"] == 1
    assert "+" in report["timestamp"] or report["timestamp"].endswith("Z")
    db.close()


def test_real_data_quality_catches_invalid_clause_text_severity_and_empty_extracted_text():
    db = TestingSessionLocal()
    user_id = uuid.uuid4()
    doc_id = uuid.uuid4()
    db.add(User(id=user_id, email="dqfail@example.com", role="user"))
    db.add(Document(id=doc_id, user_id=user_id, filename="empty.pdf", status="completed", safety_score=90, risk_level="HIGH"))
    clause = Clause(
        id=uuid.uuid4(),
        document_id=doc_id,
        clause_type="Broken",
        clause_text="   ",
        confidence_score=1.4,
    )
    db.add(clause)
    db.flush()
    db.add(RiskFlag(id=uuid.uuid4(), clause_id=clause.id, severity="EXTREME_UNKNOWN", explanation="Bad"))
    db.commit()

    svc = DataQualityService()
    ext_res = svc.validate_extracted_text(doc_id, db)
    assert ext_res.status == "fail"

    clause_res = svc.validate_clause_extraction(doc_id, db)
    assert clause_res.status == "fail"
    assert len(clause_res.details) == 3

    risk_res = svc.validate_risk_scoring(doc_id, db)
    assert risk_res.status == "warning"
    db.close()
