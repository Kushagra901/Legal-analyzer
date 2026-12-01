"""
Administration router.
Handles audit logs and pipeline monitoring endpoints.
"""


from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.auth import get_current_user
from app.core.database import get_db
from app.models import AuditLog, Document, User
from app.models.schemas import AuditLogItemResponse, PaginatedAuditLogList

router = APIRouter()


def require_admin(current_user: User = Depends(get_current_user)) -> User:
    """
    Dependency that verifies the current user has the 'admin' role.
    Raises 403 Forbidden HTTP exception if non-admin.
    """
    if current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied. Administrator privileges required."
        )
    return current_user


@router.get("/audit-logs", response_model=PaginatedAuditLogList)
def get_audit_logs(
    limit: int = Query(default=50, ge=1, le=100, description="Max audit logs to return"),
    offset: int = Query(default=0, ge=0, description="Number of audit logs to skip"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
) -> PaginatedAuditLogList:
    """
    Retrieve historical audit logs for admin overview with pagination.
    Enforces administrator access control via require_admin dependency.
    """
    total = db.query(AuditLog).count()
    logs = (
        db.query(AuditLog)
        .order_by(AuditLog.created_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )

    doc_ids = [log.document_id for log in logs if log.document_id]
    doc_map = {}
    user_map = {}
    if doc_ids:
        docs = db.query(Document).filter(Document.id.in_(doc_ids)).all()
        doc_map = {d.id: d for d in docs}
        user_ids = [d.user_id for d in docs if d.user_id]
        if user_ids:
            users = db.query(User).filter(User.id.in_(user_ids)).all()
            user_map = {u.id: u.email for u in users}

    results = []
    for log in logs:
        user_email = "system"
        if log.document_id and log.document_id in doc_map:
            doc = doc_map[log.document_id]
            if doc.user_id in user_map:
                user_email = user_map[doc.user_id]

        results.append(AuditLogItemResponse(
            id=str(log.id),
            action=log.action,
            document_id=str(log.document_id) if log.document_id else "",
            user=user_email,
            timestamp=log.created_at.strftime("%Y-%m-%d %H:%M:%S") if log.created_at else ""
        ))

    return PaginatedAuditLogList(
        items=results,
        total=total,
        limit=limit,
        offset=offset,
    )
