"""add_foreign_key_indexes

Revision ID: 791aa19f3d22
Revises: 8d25bf777106
Create Date: 2026-10-04 21:31:04.163572

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "791aa19f3d22"
down_revision: str | Sequence[str] | None = "8d25bf777106"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INDEX_SPECS = [
    ("ix_audit_logs_document_id", "audit_logs", ["document_id"]),
    ("ix_automation_runs_document_id", "automation_runs", ["document_id"]),
    ("ix_chat_messages_conversation_id", "chat_messages", ["conversation_id"]),
    ("ix_chat_messages_document_id", "chat_messages", ["document_id"]),
    ("ix_clause_reviews_clause_id", "clause_reviews", ["clause_id"]),
    ("ix_clause_reviews_document_id", "clause_reviews", ["document_id"]),
    ("ix_clauses_document_id", "clauses", ["document_id"]),
    ("ix_compliance_checks_document_id", "compliance_checks", ["document_id"]),
    ("ix_document_chunks_document_id", "document_chunks", ["document_id"]),
    ("ix_documents_user_id", "documents", ["user_id"]),
    ("ix_extracted_text_document_id", "extracted_text", ["document_id"]),
    ("ix_legal_references_document_id", "legal_references", ["document_id"]),
    ("ix_reports_document_id", "reports", ["document_id"]),
    ("ix_risk_flags_clause_id", "risk_flags", ["clause_id"]),
]


def upgrade() -> None:
    """Upgrade schema idempotently."""
    inspector = sa.inspect(op.get_bind())
    for idx_name, table_name, cols in INDEX_SPECS:
        existing = {idx["name"] for idx in inspector.get_indexes(table_name)}
        if idx_name not in existing:
            op.create_index(op.f(idx_name), table_name, cols, unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    inspector = sa.inspect(op.get_bind())
    for idx_name, table_name, _ in reversed(INDEX_SPECS):
        existing = {idx["name"] for idx in inspector.get_indexes(table_name)}
        if idx_name in existing:
            op.drop_index(op.f(idx_name), table_name=table_name)
