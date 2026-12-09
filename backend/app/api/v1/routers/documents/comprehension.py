"""
Router for plain-English clause explanations, batch simplification, feedback,
and guided-reading outlines under /api/v1/documents/{document_id}.
"""

from __future__ import annotations

import logging
import socket
import uuid
from collections import OrderedDict
from urllib.parse import urlparse

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from app.core.auth import get_accessible_document, get_current_user
from app.core.config import settings
from app.core.database import get_db
from app.core.limiter import limiter
from app.core.tracing import get_trace_id
from app.models.database_models import AutomationRun, Clause, ClauseExplanation, ExplanationFeedback, User
from app.models.schemas import (
    ClauseExplanationResponse,
    ClauseReadabilityItemResponse,
    DocumentExplanationsResponse,
    DocumentOutlineResponse,
    DocumentReadabilityResponse,
    DocumentReadabilitySummaryResponse,
    ExplanationFeedbackRequest,
    ExplanationFeedbackResponse,
    ExplanationSentenceResponse,
    GlossaryItemResponse,
    OutlineSectionResponse,
    SimplifyStatusResponse,
    SimplifyTriggerResponse,
)
from app.services.audit_service import audit_service
from app.services.readability_service import APPROX_READABILITY_NOTE, compute_readability
from app.services.simplification_service import (
    DEFAULT_EXPLANATION_DISCLAIMER,
    SUPPORTED_EXPLANATION_LANGUAGES,
    SimplificationService,
)
from app.workers.comprehension_tasks import (
    SIMPLIFY_WORKFLOW_NAME,
    execute_document_simplification,
    get_clause_highest_severity,
    get_target_simplify_clauses,
    simplify_document_task,
)

logger = logging.getLogger(__name__)

router = APIRouter()


def _validate_language(language: str) -> str:
    """Normalize and validate requested explanation language code."""
    lang = (language or "en").lower().strip()
    if lang not in SUPPORTED_EXPLANATION_LANGUAGES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Unsupported language '{language}'. Supported languages: {', '.join(sorted(SUPPORTED_EXPLANATION_LANGUAGES))}.",
        )
    return lang


def _parse_clause_in_document(db: Session, document_id: uuid.UUID, clause_id: str) -> Clause:
    """Parse clause_id UUID cleanly and fetch clause scoped to document_id."""
    try:
        clause_uuid = uuid.UUID(clause_id)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid clause ID format.",
        )

    clause = db.query(Clause).filter(Clause.id == clause_uuid, Clause.document_id == document_id).first()
    if not clause:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Clause not found in document.",
        )
    return clause


def _to_explanation_response(record: ClauseExplanation, cached_override: bool | None = None) -> ClauseExplanationResponse:
    """Serialize ClauseExplanation ORM model into Appendix C.1 API schema."""
    sentences = [
        ExplanationSentenceResponse(
            idx=int(s.get("idx", idx)),
            text=str(s.get("text") or ""),
            source_quote=str(s.get("source_quote") or ""),
            source_start=s.get("source_start"),
            source_end=s.get("source_end"),
            link_method=str(s.get("link_method") or "none"),
            faithfulness=str(s.get("faithfulness") or "unsupported"),
            issues=[str(issue) for issue in (s.get("issues") or [])],
        )
        for idx, s in enumerate(record.sentences or [])
        if isinstance(s, dict)
    ]
    glossary = [
        GlossaryItemResponse(
            term=str(g.get("term") or ""),
            meaning=str(g.get("meaning") or ""),
        )
        for g in (record.glossary or [])
        if isinstance(g, dict) and str(g.get("term") or "").strip()
    ]
    is_cached = bool(getattr(record, "_cached", False)) if cached_override is None else cached_override
    created_iso = record.created_at.isoformat() if record.created_at else ""
    return ClauseExplanationResponse(
        explanation_id=str(record.id),
        document_id=str(record.document_id),
        clause_id=str(record.clause_id),
        language=record.language,
        explanation_text=record.explanation_text,
        sentences=sentences,
        glossary=glossary,
        faithfulness_score=float(record.faithfulness_score),
        faithfulness_status=record.faithfulness_status,
        generator_tier=record.generator_tier,
        judge_tier=record.judge_tier,
        reading_grade_source=record.reading_grade_source,
        reading_grade_explained=record.reading_grade_explained,
        cached=is_cached,
        disclaimer=DEFAULT_EXPLANATION_DISCLAIMER,
        created_at=created_iso,
    )


def _is_celery_broker_reachable() -> bool:
    """Check quickly whether configured Celery/Redis broker socket responds."""
    try:
        parsed_broker = urlparse(settings.CELERY_BROKER_URL or "redis://localhost:6379/0")
        host = parsed_broker.hostname or "localhost"
        port = parsed_broker.port or (6380 if parsed_broker.scheme == "rediss" else 6379)
        with socket.create_connection((host, port), timeout=0.2):
            return True
    except Exception:
        return False


@router.post("/{document_id}/clauses/{clause_id}/explain", response_model=ClauseExplanationResponse)
@limiter.limit("10/minute")
def explain_clause_endpoint(
    request: Request,
    document_id: str,
    clause_id: str,
    language: str = Query(default="en"),
    force: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ClauseExplanationResponse:
    """Generate or fetch a cached source-linked plain-English explanation for one clause."""
    lang = _validate_language(language)
    doc = get_accessible_document(db, document_id, current_user)
    clause = _parse_clause_in_document(db, doc.id, clause_id)

    svc = SimplificationService()
    record = svc.explain_clause(db, clause, language=lang, force=force)
    is_cached = bool(getattr(record, "_cached", False))

    audit_service.log_event(
        doc.id,
        "clause_explained",
        db=db,
        details=f"clause={clause.id}, language={lang}, status={record.faithfulness_status}, cached={is_cached}",
    )
    return _to_explanation_response(record, cached_override=is_cached)


@router.post(
    "/{document_id}/simplify",
    response_model=SimplifyTriggerResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
@limiter.limit("3/minute")
def simplify_document_endpoint(
    request: Request,
    document_id: str,
    background_tasks: BackgroundTasks,
    language: str = Query(default="en"),
    force: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> SimplifyTriggerResponse:
    """Queue asynchronous batch plain-English explanations for target medium/high severity clauses."""
    lang = _validate_language(language)
    doc = get_accessible_document(db, document_id, current_user)

    existing_run = (
        db.query(AutomationRun)
        .filter(
            AutomationRun.document_id == doc.id,
            AutomationRun.workflow_name == SIMPLIFY_WORKFLOW_NAME,
        )
        .first()
    )
    if existing_run and existing_run.status in ("queued", "running"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Document simplification run is already in progress.",
        )

    target_clauses = get_target_simplify_clauses(db, doc.id)
    total = len(target_clauses)

    if existing_run is None:
        run_record = AutomationRun(
            id=uuid.uuid4(),
            document_id=doc.id,
            workflow_name=SIMPLIFY_WORKFLOW_NAME,
            status="queued",
            retry_count=0,
        )
        db.add(run_record)
    else:
        run_record = existing_run
        run_record.status = "queued"
        run_record.retry_count = (run_record.retry_count or 0) + 1
    db.commit()
    db.refresh(run_record)

    active_trace = get_trace_id()
    dispatched_task_id = str(run_record.id)
    if _is_celery_broker_reachable():
        async_res = simplify_document_task.delay(str(doc.id), lang, force, active_trace)
        if getattr(async_res, "id", None):
            dispatched_task_id = str(async_res.id)
    else:
        background_tasks.add_task(execute_document_simplification, str(doc.id), lang, force, active_trace)

    audit_service.log_event(
        doc.id,
        "document_simplify_queued",
        db=db,
        details=f"language={lang}, total={total}",
    )
    return SimplifyTriggerResponse(task_id=dispatched_task_id, state="queued", total=total)


@router.get("/{document_id}/simplify/status", response_model=SimplifyStatusResponse)
@limiter.limit("60/minute")
def get_simplify_status_endpoint(
    request: Request,
    document_id: str,
    language: str = Query(default="en"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> SimplifyStatusResponse:
    """Return batch simplification state and progress counts."""
    lang = _validate_language(language)
    doc = get_accessible_document(db, document_id, current_user)

    target_clauses = get_target_simplify_clauses(db, doc.id)
    target_ids = {c.id for c in target_clauses}
    total = len(target_ids)

    done = 0
    if target_ids:
        done = (
            db.query(ClauseExplanation)
            .filter(
                ClauseExplanation.document_id == doc.id,
                ClauseExplanation.language == lang,
                ClauseExplanation.clause_id.in_(target_ids),
            )
            .count()
        )

    run_record = (
        db.query(AutomationRun)
        .filter(
            AutomationRun.document_id == doc.id,
            AutomationRun.workflow_name == SIMPLIFY_WORKFLOW_NAME,
        )
        .first()
    )
    state = run_record.status if run_record else "idle"
    return SimplifyStatusResponse(state=state, done=min(done, total), total=total)


@router.get("/{document_id}/explanations", response_model=DocumentExplanationsResponse)
@limiter.limit("60/minute")
def list_document_explanations_endpoint(
    request: Request,
    document_id: str,
    language: str = Query(default="en"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> DocumentExplanationsResponse:
    """List all generated plain-English explanations for a document."""
    lang = _validate_language(language)
    doc = get_accessible_document(db, document_id, current_user)
    rows = (
        db.query(ClauseExplanation)
        .filter(
            ClauseExplanation.document_id == doc.id,
            ClauseExplanation.language == lang,
        )
        .order_by(ClauseExplanation.created_at.asc())
        .all()
    )
    return DocumentExplanationsResponse(
        document_id=str(doc.id),
        language=lang,
        items=[_to_explanation_response(row, cached_override=True) for row in rows],
    )


@router.get("/{document_id}/clauses/{clause_id}/explanation", response_model=ClauseExplanationResponse)
@limiter.limit("60/minute")
def get_clause_explanation_endpoint(
    request: Request,
    document_id: str,
    clause_id: str,
    language: str = Query(default="en"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ClauseExplanationResponse:
    """Fetch a single existing explanation for a clause, or 404 when absent."""
    lang = _validate_language(language)
    doc = get_accessible_document(db, document_id, current_user)
    clause = _parse_clause_in_document(db, doc.id, clause_id)

    row = (
        db.query(ClauseExplanation)
        .filter(
            ClauseExplanation.clause_id == clause.id,
            ClauseExplanation.language == lang,
        )
        .first()
    )
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Explanation not found for this clause.",
        )
    return _to_explanation_response(row, cached_override=True)


@router.post(
    "/{document_id}/clauses/{clause_id}/explanation/feedback",
    response_model=ExplanationFeedbackResponse,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("20/minute")
def submit_explanation_feedback_endpoint(
    request: Request,
    document_id: str,
    clause_id: str,
    body: ExplanationFeedbackRequest,
    language: str = Query(default="en"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ExplanationFeedbackResponse:
    """Record user helpfulness feedback against an existing clause explanation."""
    lang = _validate_language(language)
    doc = get_accessible_document(db, document_id, current_user)
    clause = _parse_clause_in_document(db, doc.id, clause_id)

    row = (
        db.query(ClauseExplanation)
        .filter(
            ClauseExplanation.clause_id == clause.id,
            ClauseExplanation.language == lang,
        )
        .first()
    )
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Explanation not found for this clause.",
        )

    fb = ExplanationFeedback(
        id=uuid.uuid4(),
        explanation_id=row.id,
        user_id=current_user.id,
        helpful=body.helpful,
        comment=body.comment.strip() if body.comment else None,
    )
    db.add(fb)
    db.commit()

    audit_service.log_event(
        doc.id,
        "explanation_feedback",
        db=db,
        details=f"clause={clause.id}, helpful={body.helpful}",
    )
    return ExplanationFeedbackResponse(status="recorded")


@router.get("/{document_id}/outline", response_model=DocumentOutlineResponse)
@limiter.limit("60/minute")
def get_document_outline_endpoint(
    request: Request,
    document_id: str,
    language: str = Query(default="en"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> DocumentOutlineResponse:
    """Build a guided-reading outline from clauses and any cached explanations."""
    lang = _validate_language(language)
    doc = get_accessible_document(db, document_id, current_user)

    clauses = (
        db.query(Clause)
        .filter(Clause.document_id == doc.id)
        .order_by(Clause.start_char.asc().nulls_last(), Clause.id.asc())
        .all()
    )
    explanations_by_clause = {
        row.clause_id: row
        for row in db.query(ClauseExplanation)
        .filter(
            ClauseExplanation.document_id == doc.id,
            ClauseExplanation.language == lang,
        )
        .all()
    }

    groups: OrderedDict[str, list[Clause]] = OrderedDict()
    total_words = 0
    for c in clauses:
        label = (c.category or c.clause_type or "General").strip() or "General"
        groups.setdefault(label, []).append(c)
        total_words += len((c.clause_text or "").split())

    sev_rank = {"high": 3, "medium": 2, "low": 1}
    sections: list[OutlineSectionResponse] = []

    for label, group_clauses in groups.items():
        clause_ids = [str(c.id) for c in group_clauses]
        group_words = sum(len((c.clause_text or "").split()) for c in group_clauses)
        reading_minutes = max(1, round(group_words / 200)) if group_words > 0 else 0

        best_sev: str | None = None
        best_rank = 0
        statuses: list[str] = []
        summary = label

        for c in group_clauses:
            if getattr(c, "risk_flags", None):
                sev = get_clause_highest_severity(c)
                r = sev_rank.get(sev, 0)
                if r > best_rank:
                    best_rank = r
                    best_sev = sev
            exp = explanations_by_clause.get(c.id)
            if exp:
                statuses.append(exp.faithfulness_status)
                if (
                    summary == label
                    and exp.faithfulness_status == "verified"
                    and isinstance(exp.sentences, list)
                    and len(exp.sentences) > 0
                ):
                    first_sent = str(exp.sentences[0].get("text") or "").strip()
                    if first_sent:
                        summary = first_sent

        if not statuses:
            exp_status = "none"
        elif all(st == "verified" for st in statuses) and len(statuses) == len(group_clauses):
            exp_status = "verified"
        elif any(st == "unverified" for st in statuses):
            exp_status = "unverified"
        else:
            exp_status = "needs_review"

        sections.append(
            OutlineSectionResponse(
                label=label,
                clause_ids=clause_ids,
                summary=summary,
                severity=best_sev,
                reading_minutes=reading_minutes,
                explanation_status=exp_status,
            )
        )

    total_reading_minutes = max(1, round(total_words / 200)) if total_words > 0 else 0
    return DocumentOutlineResponse(
        document_id=str(doc.id),
        total_reading_minutes=total_reading_minutes,
        sections=sections,
    )


def _mean_or_none(values: list[float | None]) -> float | None:
    """Compute arithmetic mean over non-None float metrics, or return None."""
    present = [float(v) for v in values if v is not None]
    if not present:
        return None
    return round(sum(present) / len(present), 2)


@router.get("/{document_id}/readability", response_model=DocumentReadabilityResponse)
@limiter.limit("60/minute")
def get_document_readability_endpoint(
    request: Request,
    document_id: str,
    language: str = Query(default="en"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> DocumentReadabilityResponse:
    """
    Compute source vs plain-English Flesch-Kincaid readability metrics across document clauses.
    English only.
    """
    lang = _validate_language(language)
    doc = get_accessible_document(db, document_id, current_user)

    clauses = (
        db.query(Clause)
        .filter(Clause.document_id == doc.id)
        .order_by(Clause.start_char.asc().nulls_last(), Clause.id.asc())
        .all()
    )
    explanations_by_clause = {
        row.clause_id: row
        for row in db.query(ClauseExplanation)
        .filter(
            ClauseExplanation.document_id == doc.id,
            ClauseExplanation.language == lang,
        )
        .all()
    }

    clause_items: list[ClauseReadabilityItemResponse] = []
    for c in clauses:
        src_metrics = compute_readability(c.clause_text or "", language=lang)
        exp = explanations_by_clause.get(c.id)

        src_grade = src_metrics.flesch_kincaid_grade
        exp_grade: float | None = None
        exp_ease: float | None = None
        exp_asl: float | None = None

        if exp is not None:
            exp_metrics = compute_readability(exp.explanation_text or "", language=lang)
            if exp.reading_grade_source is not None:
                src_grade = float(exp.reading_grade_source)
            exp_grade = (
                float(exp.reading_grade_explained)
                if exp.reading_grade_explained is not None
                else exp_metrics.flesch_kincaid_grade
            )
            exp_ease = exp_metrics.reading_ease
            exp_asl = exp_metrics.avg_sentence_length

        clause_items.append(
            ClauseReadabilityItemResponse(
                clause_id=str(c.id),
                source_grade=src_grade,
                explained_grade=exp_grade,
                reading_ease_source=src_metrics.reading_ease,
                reading_ease_explained=exp_ease,
                avg_sentence_length_source=src_metrics.avg_sentence_length,
                avg_sentence_length_explained=exp_asl,
            )
        )

    return DocumentReadabilityResponse(
        document=DocumentReadabilitySummaryResponse(
            source_grade=_mean_or_none([item.source_grade for item in clause_items]),
            explained_grade=_mean_or_none([item.explained_grade for item in clause_items]),
            reading_ease_source=_mean_or_none([item.reading_ease_source for item in clause_items]),
            reading_ease_explained=_mean_or_none([item.reading_ease_explained for item in clause_items]),
            avg_sentence_length_source=_mean_or_none([item.avg_sentence_length_source for item in clause_items]),
            avg_sentence_length_explained=_mean_or_none([item.avg_sentence_length_explained for item in clause_items]),
            note=APPROX_READABILITY_NOTE,
        ),
        clauses=clause_items,
    )
