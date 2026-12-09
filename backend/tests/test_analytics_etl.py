"""Real database integration tests for AnalyticsETLService (Phase 0 Task 0.2)."""

import json
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.models import Clause, ComplianceCheck, Document, Organization, RiskFlag, User
from app.services.analytics_etl_service import AnalyticsETLService

engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base.metadata.create_all(bind=engine)


def _create_star_schema_tables():
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS dim_document_types (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    type_name VARCHAR(100) NOT NULL UNIQUE,
                    description TEXT
                );
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS dim_clause_categories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    category_name VARCHAR(255) NOT NULL UNIQUE,
                    description TEXT
                );
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS dim_risk_levels (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    level_name VARCHAR(50) NOT NULL UNIQUE,
                    severity_order INTEGER NOT NULL,
                    color_code VARCHAR(7) NOT NULL
                );
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS fact_document_analyses (
                    id CHAR(36) PRIMARY KEY,
                    document_id CHAR(36),
                    user_id CHAR(36),
                    org_id CHAR(36),
                    document_type_id INTEGER,
                    analysis_date DATE,
                    risk_level_id INTEGER,
                    safety_score INTEGER,
                    clause_count INTEGER DEFAULT 0,
                    high_risk_clause_count INTEGER DEFAULT 0,
                    medium_risk_clause_count INTEGER DEFAULT 0,
                    low_risk_clause_count INTEGER DEFAULT 0,
                    compliance_violation_count INTEGER DEFAULT 0,
                    processing_duration_seconds FLOAT
                );
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS fact_clause_risks (
                    id CHAR(36) PRIMARY KEY,
                    clause_id CHAR(36),
                    document_id CHAR(36),
                    category_id INTEGER,
                    risk_level_id INTEGER,
                    confidence_score FLOAT,
                    analysis_date DATE
                );
                """
            )
        )
        conn.execute(
            text("INSERT OR IGNORE INTO dim_document_types (id, type_name) VALUES (1, 'Unknown')")
        )
        conn.execute(
            text(
                "INSERT OR IGNORE INTO dim_clause_categories (id, category_name) VALUES (1, 'General & Boilerplate'), (2, 'Liability & Risk')"
            )
        )
        conn.execute(
            text(
                "INSERT OR IGNORE INTO dim_risk_levels (id, level_name, severity_order, color_code) VALUES (1, 'LOW', 1, '#166534'), (2, 'MEDIUM', 2, '#854D0E'), (3, 'HIGH', 3, '#991B1B')"
            )
        )


_create_star_schema_tables()


@pytest.fixture(autouse=True)
def reset_etl_tables():
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM fact_clause_risks"))
        conn.execute(text("DELETE FROM fact_document_analyses"))
    db = TestingSessionLocal()
    db.query(ComplianceCheck).delete()
    db.query(RiskFlag).delete()
    db.query(Clause).delete()
    db.query(Document).delete()
    db.query(User).delete()
    db.query(Organization).delete()
    db.commit()
    db.close()
    yield


def test_real_etl_runs_against_actual_schema_and_is_idempotent():
    db = TestingSessionLocal()
    org_id = uuid.uuid4()
    user_id = uuid.uuid4()
    doc_id = uuid.uuid4()

    db.add(Organization(id=org_id, name="ETL Org", plan="pro"))
    db.add(User(id=user_id, org_id=org_id, email="etl@example.com", role="user"))
    db.add(
        Document(
            id=doc_id,
            user_id=user_id,
            filename="etl_msa.pdf",
            status="completed",
            safety_score=58,
            risk_level="HIGH",
            uploaded_at=datetime.now(UTC),
        )
    )
    c_high = Clause(
        id=uuid.uuid4(),
        document_id=doc_id,
        clause_type="Indemnification",
        clause_text="Provider indemnifies Client without limitation.",
        category="Liability & Risk",
        confidence_score=0.91,
    )
    c_low = Clause(
        id=uuid.uuid4(),
        document_id=doc_id,
        clause_type="Notices",
        clause_text="All notices shall be in writing.",
        category="General & Boilerplate",
        confidence_score=0.95,
    )
    db.add_all([c_high, c_low])
    db.flush()
    db.add(RiskFlag(id=uuid.uuid4(), clause_id=c_high.id, severity="HIGH", explanation="Uncapped indemnity"))
    db.add(ComplianceCheck(id=uuid.uuid4(), document_id=doc_id, rule_set="standard_nda", result=json.dumps(["Missing cap"])))
    db.add(ComplianceCheck(id=uuid.uuid4(), document_id=doc_id, rule_set="gdpr_privacy", result="[]"))
    db.commit()

    svc = AnalyticsETLService(db)
    res = svc.run_full_etl(doc_id)
    assert res["fact_document_analyses_created"] is True
    assert res["fact_clause_risks_count"] == 2

    fact_row = db.execute(
        text(
            "SELECT org_id, clause_count, high_risk_clause_count, low_risk_clause_count, compliance_violation_count FROM fact_document_analyses WHERE document_id = :doc_id"
        ),
        {"doc_id": str(doc_id)},
    ).fetchone()
    assert fact_row is not None
    assert str(fact_row[0]) == str(org_id)
    assert fact_row[1] == 2
    assert fact_row[2] == 1
    assert fact_row[3] == 1
    assert fact_row[4] == 1

    # Re-running full ETL replaces previous facts rather than duplicating
    res_second = svc.run_full_etl(doc_id)
    assert res_second["fact_clause_risks_count"] == 2
    total_facts = db.execute(
        text("SELECT COUNT(*) FROM fact_document_analyses WHERE document_id = :doc_id"),
        {"doc_id": str(doc_id)},
    ).scalar()
    assert total_facts == 1
    db.close()


def test_real_backfill_matches_lowercase_completed_documents():
    db = TestingSessionLocal()
    user_id = uuid.uuid4()
    doc_done_id = uuid.uuid4()
    doc_proc_id = uuid.uuid4()

    db.add(User(id=user_id, email="backfill@example.com", role="user"))
    db.add(Document(id=doc_done_id, user_id=user_id, filename="done.pdf", status="completed", safety_score=88, risk_level="LOW"))
    db.add(Document(id=doc_proc_id, user_id=user_id, filename="pending.pdf", status="processing"))
    db.commit()

    svc = AnalyticsETLService(db)
    backfill = svc.backfill_all_documents()
    assert backfill["status"] == "success"
    assert backfill["documents_processed"] == 1
    assert backfill["clauses_processed"] == 0
    db.close()
