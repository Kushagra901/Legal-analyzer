"""
Celery asynchronous tasks for batch plain-English document clause simplification.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from app.core.config import settings
from app.core.database import SessionLocal
from app.models.database_models import AutomationRun, Clause, Document
from app.services.audit_service import audit_service
from app.services.simplification_service import SimplificationService
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)
SIMPLIFY_WORKFLOW_NAME = "simplify"


def get_clause_highest_severity(clause: Clause) -> str:
    """Resolve highest lowercase severity from a Clause's risk_flags ('low' fallback)."""
    order = {"high": 3, "medium": 2, "low": 1}
    best = "low"
    best_rank = 0
    for rf in getattr(clause, "risk_flags", []) or []:
        sev = str(getattr(rf, "severity", "") or "low").lower().strip()
        rank = order.get(sev, 1)
        if rank > best_rank:
            best_rank = rank
            best = sev if sev in order else "low"
    return best


def get_target_simplify_clauses(db: Any, doc_id: uuid.UUID) -> list[Clause]:
    """Return document clauses whose highest risk severity is enabled for batch simplification."""
    raw_sevs = getattr(settings, "SIMPLIFY_BATCH_SEVERITIES", "MEDIUM,HIGH") or "MEDIUM,HIGH"
    allowed = {s.strip().lower() for s in raw_sevs.split(",") if s.strip()}
    if not allowed:
        allowed = {"medium", "high"}

    clauses = db.query(Clause).filter(Clause.document_id == doc_id).all()
    return [c for c in clauses if get_clause_highest_severity(c) in allowed]


def execute_document_simplification(
    document_id: str,
    language: str = "en",
    force: bool = False,
    trace_id: str | None = None,
    session_factory: Any = None,
) -> dict[str, Any]:
    """
    Execute plain-English simplification sequentially/bounded across target document clauses
    with idempotency guarded by automation_runs (workflow_name='simplify').
    """
    from app.core.tracing import get_trace_id, set_trace_id

    resolved_trace = set_trace_id(trace_id or get_trace_id())
    factory = session_factory or SessionLocal
    db = factory()

    try:
        doc_uuid = uuid.UUID(str(document_id))
        doc = db.query(Document).filter(Document.id == doc_uuid).first()
        if not doc:
            logger.error(
                "Simplify task skipped; document not found",
                extra={"document_id": document_id, "trace_id": resolved_trace},
            )
            return {"document_id": document_id, "state": "failed", "done": 0, "total": 0}

        existing_run = (
            db.query(AutomationRun)
            .filter(
                AutomationRun.document_id == doc.id,
                AutomationRun.workflow_name == SIMPLIFY_WORKFLOW_NAME,
            )
            .first()
        )
        if existing_run and existing_run.status == "running":
            logger.info(
                "Skipping concurrent simplify dispatch; run already running",
                extra={"document_id": document_id, "trace_id": resolved_trace},
            )
            return {"document_id": document_id, "state": "running", "skipped": True}

        if existing_run is None:
            existing_run = AutomationRun(
                id=uuid.uuid4(),
                document_id=doc.id,
                workflow_name=SIMPLIFY_WORKFLOW_NAME,
                status="running",
                retry_count=0,
            )
            db.add(existing_run)
        else:
            prev_status = existing_run.status
            existing_run.status = "running"
            if prev_status in ("completed", "failed"):
                existing_run.retry_count = (existing_run.retry_count or 0) + 1
        db.commit()

        target_clauses = get_target_simplify_clauses(db, doc.id)
        total = len(target_clauses)
        simplifier = SimplificationService()
        done = 0

        for clause in target_clauses:
            simplifier.explain_clause(db, clause, language=language, force=force)
            done += 1

        existing_run = (
            db.query(AutomationRun)
            .filter(
                AutomationRun.document_id == doc.id,
                AutomationRun.workflow_name == SIMPLIFY_WORKFLOW_NAME,
            )
            .first()
        )
        if existing_run:
            existing_run.status = "completed"
            db.commit()

        audit_service.log_event(
            doc.id,
            "document_simplify_completed",
            db=db,
            details=f"language={language}, done={done}, total={total}",
        )
        return {"document_id": document_id, "state": "completed", "done": done, "total": total}
    except Exception as exc:
        db.rollback()
        logger.exception("Document simplification task failed for %s: %s", document_id, exc)
        try:
            doc_uuid = uuid.UUID(str(document_id))
            failed_run = (
                db.query(AutomationRun)
                .filter(
                    AutomationRun.document_id == doc_uuid,
                    AutomationRun.workflow_name == SIMPLIFY_WORKFLOW_NAME,
                )
                .first()
            )
            if failed_run:
                failed_run.status = "failed"
                db.commit()
        except Exception as inner_exc:
            db.rollback()
            logger.warning("Failed to mark simplify AutomationRun failed for %s: %s", document_id, inner_exc)
        return {"document_id": document_id, "state": "failed", "done": 0, "total": 0}
    finally:
        db.close()


@celery_app.task(name="app.workers.comprehension_tasks.simplify_document_task", bind=True)
def simplify_document_task(
    self,
    document_id: str,
    language: str = "en",
    force: bool = False,
    trace_id: str | None = None,
) -> dict[str, Any]:
    """Celery task wrapper for document batch clause simplification."""
    return execute_document_simplification(
        document_id=document_id,
        language=language,
        force=force,
        trace_id=trace_id,
    )
