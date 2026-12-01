"""Model Context Protocol (MCP) server for Legal Analyzer.

Exposes legal document analysis data and tools via the MCP standard protocol,
allowing authenticated LLM clients (Claude Desktop, Cursor, etc.) and internal
services to query tenant-scoped document analysis results, clauses, compliance,
and audit trails.
"""

import json
import uuid
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.auth import get_current_user
from app.core.database import get_db
from app.models.database_models import AuditLog, Clause, ComplianceCheck, Document, RiskFlag, User

TOOLS = [
    {
        "name": "search_documents",
        "description": "Search documents by filename or status",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Filename search query"},
                "status_filter": {"type": "string", "description": "Status to filter by"},
                "limit": {"type": "integer", "description": "Max number of results to return", "default": 10},
            },
            "required": [],
        },
    },
    {
        "name": "get_document_analysis",
        "description": "Get full analysis for a document by ID",
        "inputSchema": {
            "type": "object",
            "properties": {
                "document_id": {"type": "string", "description": "Document ID"},
            },
            "required": ["document_id"],
        },
    },
    {
        "name": "search_clauses",
        "description": "Search clauses by text content, optionally filter by severity",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Clause text search query"},
                "severity_filter": {"type": "string", "description": "Severity filter (e.g., HIGH, MEDIUM, LOW)"},
                "limit": {"type": "integer", "description": "Max number of results", "default": 10},
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_risk_summary",
        "description": "Get risk distribution summary for the corpus",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "check_compliance",
        "description": "Run compliance check against a rule set",
        "inputSchema": {
            "type": "object",
            "properties": {
                "document_id": {"type": "string", "description": "Document ID"},
                "rule_set": {"type": "string", "description": "Rule set to check against"},
            },
            "required": ["document_id", "rule_set"],
        },
    },
    {
        "name": "get_audit_trail",
        "description": "Retrieve audit log for a document",
        "inputSchema": {
            "type": "object",
            "properties": {
                "document_id": {"type": "string", "description": "Document ID"},
                "limit": {"type": "integer", "description": "Max number of log entries", "default": 50},
            },
            "required": ["document_id"],
        },
    },
]


def _parse_doc_uuid(document_id: str | uuid.UUID) -> uuid.UUID | None:
    """Safely parse a string or UUID into a UUID object, returning None if malformed."""
    if isinstance(document_id, uuid.UUID):
        return document_id
    if not isinstance(document_id, str) or not document_id.strip():
        return None
    try:
        return uuid.UUID(document_id.strip())
    except ValueError:
        return None


def _is_admin(current_user: User | None) -> bool:
    """Return True only when user is an administrator or system bypass principal."""
    return bool(current_user and getattr(current_user, "role", None) == "admin")


def _can_access_document(doc: Any, current_user: User | None) -> bool:
    """Verify tenant ownership unless current_user has admin role or is omitted in unit-level calls."""
    if current_user is None or _is_admin(current_user):
        return True
    return str(getattr(doc, "user_id", "")) == str(current_user.id)


def search_documents(
    db: Session,
    query: str = "",
    status_filter: str | None = None,
    limit: int = 10,
    current_user: User | None = None,
) -> dict[str, Any]:
    """Search tenant-scoped documents by filename or status."""
    q = db.query(Document)
    if current_user is not None and not _is_admin(current_user):
        q = q.filter(Document.user_id == current_user.id)
    if query:
        q = q.filter(Document.filename.ilike(f"%{query}%"))
    if status_filter:
        q = q.filter(Document.status == status_filter)
    docs = q.limit(limit).all()
    return {
        "results": [
            {
                "id": str(d.id),
                "filename": d.filename,
                "status": d.status,
                "safety_score": getattr(d, "safety_score", None),
            }
            for d in docs
        ]
    }


def get_document_analysis(
    db: Session,
    document_id: str,
    current_user: User | None = None,
) -> dict[str, Any]:
    """Get full analysis for an authorized document by ID."""
    doc_uuid = _parse_doc_uuid(document_id)
    if doc_uuid is None:
        return {"error": "Invalid document ID format"}

    doc = db.query(Document).filter(Document.id == doc_uuid).first()
    if not doc:
        return {"error": "Document not found"}
    if not _can_access_document(doc, current_user):
        return {"error": "Access denied"}

    clauses = db.query(Clause).filter(Clause.document_id == doc_uuid).all()
    flags = db.query(RiskFlag).join(Clause).filter(Clause.document_id == doc_uuid).all()
    compliance = db.query(ComplianceCheck).filter(ComplianceCheck.document_id == doc_uuid).all()

    summary_val = getattr(doc, "summary", None) or ""
    if isinstance(summary_val, dict):
        summary_val = str(summary_val.get("risk_posture") or summary_val.get("text") or "")

    return {
        "document_id": str(doc.id),
        "filename": doc.filename,
        "status": getattr(doc, "status", None),
        "summary": summary_val,
        "key_terms": getattr(doc, "key_terms", None),
        "error_message": getattr(doc, "error_message", None),
        "safety_score": getattr(doc, "safety_score", None),
        "risk_level": getattr(doc, "risk_level", None),
        "clauses": [
            {
                "id": str(c.id),
                "clause_type": c.clause_type,
                "text": getattr(c, "clause_text", getattr(c, "text", "")),
            }
            for c in clauses
        ],
        "risk_flags": [
            {
                "id": str(f.id),
                "description": getattr(f, "explanation", getattr(f, "description", "")),
                "severity": f.severity,
            }
            for f in flags
        ],
        "compliance_results": [
            {
                "rule_set": c.rule_set,
                "result": getattr(c, "result", "[]"),
            }
            for c in compliance
        ],
    }


def search_clauses(
    db: Session,
    query: str,
    severity_filter: str | None = None,
    limit: int = 10,
    current_user: User | None = None,
) -> dict[str, Any]:
    """Search tenant-scoped clauses by text content and optional RiskFlag severity."""
    q = db.query(Clause)
    if current_user is not None and not _is_admin(current_user):
        q = q.join(Document, Clause.document_id == Document.id).filter(
            Document.user_id == current_user.id
        )
    if query:
        q = q.filter(Clause.clause_text.ilike(f"%{query}%"))
    if severity_filter and severity_filter.strip():
        q = q.join(RiskFlag, RiskFlag.clause_id == Clause.id).filter(
            func.upper(RiskFlag.severity) == severity_filter.strip().upper()
        )
    clauses = q.limit(limit).all()
    return {
        "results": [
            {
                "id": str(c.id),
                "document_id": str(c.document_id),
                "clause_type": getattr(c, "clause_type", None),
                "text": getattr(c, "clause_text", getattr(c, "text", "")),
            }
            for c in clauses
        ]
    }


def get_risk_summary(
    db: Session,
    current_user: User | None = None,
) -> dict[str, Any]:
    """Get risk distribution summary scoped to the authenticated tenant (or full corpus for admin)."""
    risk_q = db.query(Document.risk_level, func.count(Document.id))
    avg_q = db.query(func.avg(Document.safety_score))
    if current_user is not None and not _is_admin(current_user):
        risk_q = risk_q.filter(Document.user_id == current_user.id)
        avg_q = avg_q.filter(Document.user_id == current_user.id)

    risk_counts = risk_q.group_by(Document.risk_level).all()
    avg_score = avg_q.scalar()

    return {
        "risk_distribution": {str(level): count for level, count in risk_counts},
        "average_safety_score": float(avg_score) if avg_score is not None else None,
    }


def check_compliance(
    db: Session,
    document_id: str,
    rule_set: str,
    current_user: User | None = None,
) -> dict[str, Any]:
    """Run real compliance check against a rule set for an authorized document."""
    doc_uuid = _parse_doc_uuid(document_id)
    if doc_uuid is None:
        return {"error": "Invalid document ID format"}

    doc = db.query(Document).filter(Document.id == doc_uuid).first()
    if not doc:
        return {"error": "Document not found"}
    if not _can_access_document(doc, current_user):
        return {"error": "Access denied"}

    from app.services.compliance_service import ComplianceService

    service = ComplianceService()
    result = service.check_compliance(doc_uuid, rule_set=rule_set, db=db)
    violations = result.get("violations", [])
    return {
        "document_id": str(doc_uuid),
        "rule_set": result.get("rule_set", rule_set),
        "status": "PASS" if not violations else "FAIL",
        "violations": violations,
    }


def get_audit_trail(
    db: Session,
    document_id: str,
    limit: int = 50,
    current_user: User | None = None,
) -> dict[str, Any]:
    """Retrieve audit log for an authorized document."""
    doc_uuid = _parse_doc_uuid(document_id)
    if doc_uuid is None:
        return {"error": "Invalid document ID format"}

    doc = db.query(Document).filter(Document.id == doc_uuid).first()
    if not doc:
        return {"error": "Document not found"}
    if not _can_access_document(doc, current_user):
        return {"error": "Access denied"}

    logs = (
        db.query(AuditLog)
        .filter(AuditLog.document_id == doc_uuid)
        .order_by(AuditLog.created_at.desc())
        .limit(limit)
        .all()
    )
    return {
        "audit_trail": [
            {
                "id": str(log.id),
                "document_id": str(log.document_id) if log.document_id else None,
                "action": log.action,
                "timestamp": str(log.created_at),
            }
            for log in logs
        ]
    }


class MCPServer:
    """Model Context Protocol (MCP) server for Legal Analyzer."""

    def __init__(self, db: Session, current_user: User | None = None):
        self.db = db
        self.current_user = current_user
        self.tool_handlers = {
            "search_documents": search_documents,
            "get_document_analysis": get_document_analysis,
            "search_clauses": search_clauses,
            "get_risk_summary": get_risk_summary,
            "check_compliance": check_compliance,
            "get_audit_trail": get_audit_trail,
        }

    def handle_request(self, request_json: dict) -> dict:
        """Main dispatcher for MCP JSON-RPC requests."""
        method = request_json.get("method")
        params = request_json.get("params") or {}
        request_id = request_json.get("id")

        response: dict[str, Any] = {"jsonrpc": "2.0", "id": request_id}

        try:
            if method == "initialize":
                response["result"] = {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}, "resources": {}},
                    "serverInfo": {"name": "legal-analyzer-mcp", "version": "1.0.0"},
                }
            elif method == "tools/list":
                response["result"] = {"tools": TOOLS}
            elif method == "tools/call":
                tool_name = params.get("name")
                tool_args = dict(params.get("arguments") or {})

                if tool_name in self.tool_handlers:
                    handler = self.tool_handlers[tool_name]
                    result = handler(self.db, **tool_args, current_user=self.current_user)
                    response["result"] = {
                        "content": [{"type": "text", "text": json.dumps(result)}],
                        "isError": "error" in result if isinstance(result, dict) else False,
                    }
                else:
                    response["error"] = {"code": -32601, "message": f"Tool {tool_name} not found"}
            elif method == "resources/list":
                response["result"] = {
                    "resources": [
                        {
                            "uri": "legal://documents",
                            "name": "Documents List",
                            "mimeType": "application/json",
                        },
                        {
                            "uri": "legal://corpus/risk-summary",
                            "name": "Corpus Risk Summary",
                            "mimeType": "application/json",
                        },
                    ]
                }
            elif method == "resources/read":
                uri = params.get("uri")
                if uri == "legal://documents":
                    docs = search_documents(self.db, limit=100, current_user=self.current_user)
                    content = json.dumps(docs)
                elif uri == "legal://corpus/risk-summary":
                    summary = get_risk_summary(self.db, current_user=self.current_user)
                    content = json.dumps(summary)
                else:
                    content = json.dumps({"error": "Resource not found"})

                response["result"] = {
                    "contents": [{"uri": uri, "mimeType": "application/json", "text": content}]
                }
            else:
                response["error"] = {"code": -32601, "message": "Method not found"}
        except TypeError as e:
            response["error"] = {"code": -32602, "message": f"Invalid tool parameters: {e}"}
        except Exception as e:
            response["error"] = {"code": -32000, "message": str(e)}

        return response


def create_mcp_router() -> APIRouter:
    """Create authenticated FastAPI router for MCP server."""
    router = APIRouter()

    @router.post("/mcp")
    async def mcp_endpoint(
        request: Request,
        db: Session = Depends(get_db),
        current_user: User = Depends(get_current_user),
    ):
        """Execute an authenticated, tenant-scoped MCP JSON-RPC request."""
        request_json = await request.json()
        server = MCPServer(db, current_user=current_user)
        response = server.handle_request(request_json)
        return JSONResponse(content=response)

    return router
