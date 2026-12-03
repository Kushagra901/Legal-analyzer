"""
Tests for Task 0.3: execute_document_analysis idempotency guard via automation_runs,
transactional replacement of prior rows on rerun, and compliance ruleset detection.
"""

import uuid
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.models import (
    AuditLog,
    AutomationRun,
    Clause,
    ComplianceCheck,
    Document,
    ExtractedText,
    LegalReference,
    RiskFlag,
)
from app.workers.tasks import PIPELINE_WORKFLOW_NAME, execute_document_analysis

engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base.metadata.create_all(bind=engine)


@pytest.fixture(autouse=True)
def clean_db():
    """Reset in-memory tables between tests."""
    db = TestingSessionLocal()
    db.query(AuditLog).delete()
    db.query(AutomationRun).delete()
    db.query(RiskFlag).delete()
    db.query(Clause).delete()
    db.query(ComplianceCheck).delete()
    db.query(LegalReference).delete()
    db.query(ExtractedText).delete()
    db.query(Document).delete()
    db.commit()
    db.close()


def _seed_document(filename: str, text_content: str, status: str = "queued") -> uuid.UUID:
    """Insert a Document and its ExtractedText row into the test database."""
    db = TestingSessionLocal()
    doc_id = uuid.uuid4()
    doc = Document(
        id=doc_id,
        user_id=uuid.UUID("00000000-0000-0000-0000-000000000000"),
        filename=filename,
        status=status,
    )
    db.add(doc)
    db.add(
        ExtractedText(
            id=uuid.uuid4(),
            document_id=doc_id,
            content=text_content,
            method="native",
        )
    )
    db.commit()
    db.close()
    return doc_id


SAMPLE_ANALYSIS = {
    "summary": "Service level agreement summary.",
    "plain_english_summary": "Summary in plain English.",
    "document_overview": "SaaS Agreement",
    "parties": ["Vendor", "Customer"],
    "key_dates": ["2026-01-01"],
    "missing_sections": [],
    "clauses": [
        {
            "clause_type": "Limitation of Liability",
            "clause_text": "Liability is capped at 12 months fees.",
            "category": "Cap On Liability",
            "confidence_score": 0.91,
            "severity": "MEDIUM",
            "explanation": "Standard liability cap.",
        },
        {
            "clause_type": "Governing Law",
            "clause_text": "Governed by Delaware law.",
            "category": "Governing Law",
            "confidence_score": 0.96,
            "severity": "HIGH",
            "explanation": "Exclusive out-of-state venue.",
        },
    ],
    "citations": [{"source": "UCC", "citation": "UCC Art. 2"}],
}


def test_rerun_does_not_duplicate_rows_and_uses_detected_ruleset(monkeypatch):
    """Rerunning execute_document_analysis replaces prior rows atomically without duplication."""
    monkeypatch.setattr("app.workers.tasks.SessionLocal", TestingSessionLocal)
    doc_id = _seed_document(
        "enterprise_saas_sla.pdf",
        "This Master Services and Software as a Service (SaaS) SLA sets uptime guarantees.",
    )

    with (
        patch("app.workers.tasks.LLMService.analyze_contract", return_value=SAMPLE_ANALYSIS),
        patch("app.workers.tasks.EmbeddingService.chunk_and_embed_document", return_value=None),
    ):
        execute_document_analysis(str(doc_id))
        execute_document_analysis(str(doc_id))

    db = TestingSessionLocal()
    clauses = db.query(Clause).filter(Clause.document_id == doc_id).all()
    risk_flags = db.query(RiskFlag).join(Clause, RiskFlag.clause_id == Clause.id).filter(Clause.document_id == doc_id).all()
    compliance_rows = db.query(ComplianceCheck).filter(ComplianceCheck.document_id == doc_id).all()
    refs = db.query(LegalReference).filter(LegalReference.document_id == doc_id).all()
    run = (
        db.query(AutomationRun)
        .filter(AutomationRun.document_id == doc_id, AutomationRun.workflow_name == PIPELINE_WORKFLOW_NAME)
        .first()
    )
    doc = db.query(Document).filter(Document.id == doc_id).first()

    assert len(clauses) == 2
    assert len(risk_flags) == 2
    assert len(compliance_rows) == 1
    assert compliance_rows[0].rule_set == "saas_service_agreement"
    assert len(refs) == 1
    assert run is not None
    assert run.status == "completed"
    assert run.retry_count == 1
    assert doc is not None
    assert doc.status == "completed"
    db.close()


def test_concurrent_running_dispatch_is_ignored(monkeypatch):
    """Concurrent execute_document_analysis call returns early when AutomationRun is running."""
    monkeypatch.setattr("app.workers.tasks.SessionLocal", TestingSessionLocal)
    doc_id = _seed_document("concurrent_nda.pdf", "Confidential NDA terms.", status="processing")

    db = TestingSessionLocal()
    db.add(
        AutomationRun(
            id=uuid.uuid4(),
            document_id=doc_id,
            workflow_name=PIPELINE_WORKFLOW_NAME,
            status="running",
            retry_count=0,
        )
    )
    db.commit()
    db.close()

    with patch("app.workers.tasks.LLMService.analyze_contract") as mock_llm:
        execute_document_analysis(str(doc_id))

    assert mock_llm.call_count == 0
    db = TestingSessionLocal()
    assert db.query(Clause).filter(Clause.document_id == doc_id).count() == 0
    run = db.query(AutomationRun).filter(AutomationRun.document_id == doc_id).first()
    assert run is not None
    assert run.status == "running"
    db.close()


def test_failed_rerun_preserves_prior_rows_and_marks_run_failed(monkeypatch):
    """If rerun fails before commit, prior analysis rows are preserved and run status is failed."""
    monkeypatch.setattr("app.workers.tasks.SessionLocal", TestingSessionLocal)
    doc_id = _seed_document("retry_nda.pdf", "Standard mutual NDA obligations.")

    with (
        patch("app.workers.tasks.LLMService.analyze_contract", return_value=SAMPLE_ANALYSIS),
        patch("app.workers.tasks.EmbeddingService.chunk_and_embed_document", return_value=None),
    ):
        execute_document_analysis(str(doc_id))

    with patch("app.workers.tasks.LLMService.analyze_contract", side_effect=RuntimeError("LLM outage")):
        execute_document_analysis(str(doc_id))

    db = TestingSessionLocal()
    assert db.query(Clause).filter(Clause.document_id == doc_id).count() == 2
    doc = db.query(Document).filter(Document.id == doc_id).first()
    run = db.query(AutomationRun).filter(AutomationRun.document_id == doc_id).first()
    assert doc is not None
    assert doc.status == "failed"
    assert run is not None
    assert run.status == "failed"
    db.close()
