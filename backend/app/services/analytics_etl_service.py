"""Analytics ETL service loading operational document analysis into the star schema."""

import logging
import uuid
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


def _dialect_name(db: Session) -> str:
    """Return SQLAlchemy dialect name cleanly, defaulting to 'mock' for mocked sessions."""
    try:
        bind = db.get_bind()
        name = getattr(getattr(bind, "dialect", None), "name", None)
        return str(name) if isinstance(name, str) else "mock"
    except Exception:
        return "mock"


def _bind_uuid(value: UUID | str, dialect: str) -> UUID | str:
    """Format UUID parameters cleanly for SQLite text storage vs PostgreSQL UUID."""
    if dialect == "sqlite":
        return str(value)
    return value


class AnalyticsETLService:
    """ETL service that transforms operational document analysis data into the analytics star schema."""

    def __init__(self, db: Session):
        """Initialize service with an active SQLAlchemy session."""
        self.db = db

    def populate_fact_document_analyses(self, document_id: UUID) -> dict:
        """
        Extract document analysis data and load into fact_document_analyses.
        Looks up dimension keys, calculates clause counts by risk_flags severity,
        and inserts the fact row.
        """
        dialect = _dialect_name(self.db)
        doc_param = _bind_uuid(document_id, dialect)
        fact_id = _bind_uuid(uuid.uuid4(), dialect)
        today_param = datetime.now(UTC).date()
        if dialect == "sqlite":
            today_param = today_param.isoformat()

        try:
            query = text(
                """
                WITH doc_info AS (
                    SELECT
                        d.id AS doc_id,
                        d.user_id,
                        u.org_id,
                        d.safety_score,
                        d.risk_level,
                        (SELECT id FROM dim_document_types WHERE type_name = 'Unknown' LIMIT 1) AS doc_type_id,
                        :analysis_date AS analysis_date,
                        COALESCE(rl.id, (SELECT id FROM dim_risk_levels WHERE level_name = 'LOW' LIMIT 1)) AS risk_level_id
                    FROM documents d
                    LEFT JOIN users u ON u.id = d.user_id
                    LEFT JOIN dim_risk_levels rl ON UPPER(rl.level_name) = UPPER(COALESCE(d.risk_level, 'LOW'))
                    WHERE d.id = :document_id
                ),
                clause_stats AS (
                    SELECT
                        c.document_id,
                        COUNT(DISTINCT c.id) AS total_clauses,
                        SUM(CASE WHEN UPPER(COALESCE(rf.severity, 'LOW')) = 'HIGH' THEN 1 ELSE 0 END) AS high_risk_count,
                        SUM(CASE WHEN UPPER(COALESCE(rf.severity, 'LOW')) = 'MEDIUM' THEN 1 ELSE 0 END) AS medium_risk_count,
                        SUM(CASE WHEN UPPER(COALESCE(rf.severity, 'LOW')) = 'LOW' THEN 1 ELSE 0 END) AS low_risk_count
                    FROM clauses c
                    LEFT JOIN risk_flags rf ON rf.clause_id = c.id
                    WHERE c.document_id = :document_id
                    GROUP BY c.document_id
                ),
                compliance_stats AS (
                    SELECT
                        document_id,
                        SUM(CASE WHEN TRIM(COALESCE(result, '[]')) NOT IN ('', '[]', 'null') THEN 1 ELSE 0 END) AS violation_count
                    FROM compliance_checks
                    WHERE document_id = :document_id
                    GROUP BY document_id
                )
                INSERT INTO fact_document_analyses (
                    id, document_id, user_id, org_id, document_type_id, analysis_date, risk_level_id,
                    safety_score, clause_count, high_risk_clause_count, medium_risk_clause_count,
                    low_risk_clause_count, compliance_violation_count, processing_duration_seconds
                )
                SELECT
                    :fact_id,
                    di.doc_id, di.user_id, di.org_id, di.doc_type_id, di.analysis_date, di.risk_level_id,
                    di.safety_score,
                    COALESCE(cs.total_clauses, 0),
                    COALESCE(cs.high_risk_count, 0),
                    COALESCE(cs.medium_risk_count, 0),
                    COALESCE(cs.low_risk_count, 0),
                    COALESCE(comp.violation_count, 0),
                    0.0
                FROM doc_info di
                LEFT JOIN clause_stats cs ON cs.document_id = di.doc_id
                LEFT JOIN compliance_stats comp ON comp.document_id = di.doc_id
                RETURNING id;
                """
            )

            result = self.db.execute(
                query,
                {
                    "document_id": doc_param,
                    "fact_id": fact_id,
                    "analysis_date": today_param,
                },
            )
            row = result.fetchone()
            self.db.commit()

            if row:
                logger.info("Populated fact_document_analyses for document %s", document_id)
                return {"id": str(row[0]), "status": "success"}
            return {"status": "error", "message": "Failed to create fact row"}
        except Exception as e:
            self.db.rollback()
            logger.error("Error populating fact_document_analyses: %s", e)
            raise

    def populate_fact_clause_risks(self, document_id: UUID) -> int:
        """Extract clause risk data and load into fact_clause_risks."""
        dialect = _dialect_name(self.db)
        doc_param = _bind_uuid(document_id, dialect)
        today_param = datetime.now(UTC).date()
        if dialect == "sqlite":
            today_param = today_param.isoformat()

        try:
            if dialect == "sqlite":
                select_q = text(
                    """
                    SELECT
                        c.id AS clause_id,
                        c.document_id,
                        COALESCE(
                            dc.id,
                            (SELECT id FROM dim_clause_categories WHERE category_name = 'General & Boilerplate' LIMIT 1)
                        ) AS category_id,
                        COALESCE(
                            rl.id,
                            (SELECT id FROM dim_risk_levels WHERE level_name = 'LOW' LIMIT 1)
                        ) AS risk_level_id,
                        c.confidence_score
                    FROM clauses c
                    LEFT JOIN risk_flags rf ON rf.clause_id = c.id
                    LEFT JOIN dim_clause_categories dc ON dc.category_name = c.category
                    LEFT JOIN dim_risk_levels rl ON UPPER(rl.level_name) = UPPER(COALESCE(rf.severity, 'LOW'))
                    WHERE c.document_id = :document_id;
                    """
                )
                rows = self.db.execute(select_q, {"document_id": doc_param}).fetchall()
                insert_q = text(
                    """
                    INSERT INTO fact_clause_risks (
                        id, clause_id, document_id, category_id, risk_level_id,
                        confidence_score, analysis_date
                    )
                    VALUES (
                        :id, :clause_id, :document_id, :category_id, :risk_level_id,
                        :confidence_score, :analysis_date
                    );
                    """
                )
                for row in rows:
                    self.db.execute(
                        insert_q,
                        {
                            "id": str(uuid.uuid4()),
                            "clause_id": row[0],
                            "document_id": row[1],
                            "category_id": row[2],
                            "risk_level_id": row[3],
                            "confidence_score": row[4],
                            "analysis_date": today_param,
                        },
                    )
                self.db.commit()
                rows_inserted = len(rows)
                logger.info("Inserted %d rows into fact_clause_risks for document %s", rows_inserted, document_id)
                return rows_inserted

            query = text(
                """
                INSERT INTO fact_clause_risks (
                    id, clause_id, document_id, category_id, risk_level_id,
                    confidence_score, analysis_date
                )
                SELECT
                    gen_random_uuid(),
                    c.id,
                    c.document_id,
                    COALESCE(dc.id, (SELECT id FROM dim_clause_categories WHERE category_name = 'General & Boilerplate' LIMIT 1)),
                    COALESCE(rl.id, (SELECT id FROM dim_risk_levels WHERE level_name = 'LOW' LIMIT 1)),
                    c.confidence_score,
                    :analysis_date
                FROM clauses c
                LEFT JOIN risk_flags rf ON rf.clause_id = c.id
                LEFT JOIN dim_clause_categories dc ON dc.category_name = c.category
                LEFT JOIN dim_risk_levels rl ON UPPER(rl.level_name) = UPPER(COALESCE(rf.severity, 'LOW'))
                WHERE c.document_id = :document_id
                RETURNING id;
                """
            )
            result = self.db.execute(query, {"document_id": doc_param, "analysis_date": today_param})
            rows_inserted = result.rowcount
            self.db.commit()
            logger.info("Inserted %d rows into fact_clause_risks for document %s", rows_inserted, document_id)
            return rows_inserted
        except Exception as e:
            self.db.rollback()
            logger.error("Error populating fact_clause_risks: %s", e)
            raise

    def run_full_etl(self, document_id: UUID) -> dict:
        """Run complete ETL pipeline for a single document after analysis."""
        dialect = _dialect_name(self.db)
        doc_param = _bind_uuid(document_id, dialect)
        try:
            logger.info("Running full ETL for document %s", document_id)
            self.db.execute(
                text("DELETE FROM fact_clause_risks WHERE document_id = :doc_id"),
                {"doc_id": doc_param},
            )
            self.db.execute(
                text("DELETE FROM fact_document_analyses WHERE document_id = :doc_id"),
                {"doc_id": doc_param},
            )

            fact_doc = self.populate_fact_document_analyses(document_id)
            clauses_count = self.populate_fact_clause_risks(document_id)

            return {
                "document_id": str(document_id),
                "fact_document_analyses_created": fact_doc.get("status") == "success",
                "fact_clause_risks_count": clauses_count,
            }
        except Exception as e:
            self.db.rollback()
            logger.error("Failed to run full ETL for document %s: %s", document_id, e)
            return {"error": str(e)}

    def backfill_all_documents(self) -> dict:
        """Backfill fact tables for all completed analyzed documents."""
        try:
            logger.info("Starting backfill for all documents")
            query = text("SELECT id FROM documents WHERE LOWER(status) = 'completed'")
            result = self.db.execute(query)
            docs = result.fetchall()

            docs_processed = 0
            clauses_processed = 0

            for doc in docs:
                raw_id = doc[0]
                doc_uuid = raw_id if isinstance(raw_id, UUID) else UUID(str(raw_id))
                res = self.run_full_etl(doc_uuid)
                if res.get("fact_document_analyses_created"):
                    docs_processed += 1
                    clauses_processed += res.get("fact_clause_risks_count", 0)

            return {
                "status": "success",
                "documents_processed": docs_processed,
                "clauses_processed": clauses_processed,
            }
        except Exception as e:
            logger.error("Error in backfill_all_documents: %s", e)
            return {"status": "error", "message": str(e)}
