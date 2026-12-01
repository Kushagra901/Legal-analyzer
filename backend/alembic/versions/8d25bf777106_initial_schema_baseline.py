"""initial_schema_baseline

Revision ID: 8d25bf777106
Revises:
Create Date: 2026-10-03 19:49:50.006423

Supports both existing databases (pre-Alembic SQL 0001..0007) and fresh databases
by creating missing baseline tables before reconciling legacy indexes and types.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

import app.models.database_models
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "8d25bf777106"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _has_index(inspector: sa.Inspector, table_name: str, index_name: str) -> bool:
    """Return True if index_name exists on table_name."""
    return any(idx["name"] == index_name for idx in inspector.get_indexes(table_name))


def _has_fk(inspector: sa.Inspector, table_name: str, fk_name: str) -> bool:
    """Return True if foreign key constraint fk_name exists on table_name."""
    return any(fk["name"] == fk_name for fk in inspector.get_foreign_keys(table_name))


def upgrade() -> None:
    """Upgrade schema cleanly on either fresh or legacy-bootstrapped databases."""
    conn = op.get_bind()
    is_pg = conn.dialect.name == "postgresql"
    if is_pg:
        conn.execute(sa.text('CREATE EXTENSION IF NOT EXISTS "uuid-ossp";'))
        conn.execute(sa.text("CREATE EXTENSION IF NOT EXISTS vector;"))

    inspector = sa.inspect(conn)
    existing_tables = set(inspector.get_table_names())

    if "organizations" not in existing_tables:
        op.create_table(
            "organizations",
            sa.Column("id", app.models.database_models.GUID(), nullable=False),
            sa.Column("name", sa.String(length=255), nullable=False),
            sa.Column("plan", sa.String(length=50), server_default="free", nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )

    if "users" not in existing_tables:
        op.create_table(
            "users",
            sa.Column("id", app.models.database_models.GUID(), nullable=False),
            sa.Column("org_id", app.models.database_models.GUID(), nullable=True),
            sa.Column("email", sa.String(length=255), nullable=False),
            sa.Column("role", sa.String(length=50), server_default="user", nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("email"),
        )

    if "documents" not in existing_tables:
        op.create_table(
            "documents",
            sa.Column("id", app.models.database_models.GUID(), nullable=False),
            sa.Column("user_id", app.models.database_models.GUID(), nullable=False),
            sa.Column("filename", sa.String(length=255), nullable=False),
            sa.Column("status", sa.String(length=50), server_default="pending", nullable=False),
            sa.Column("uploaded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("summary", sa.Text(), nullable=True),
            sa.Column("safety_score", sa.Integer(), nullable=True),
            sa.Column("risk_level", sa.String(length=50), nullable=True),
            sa.Column("parties", sa.JSON(), nullable=True),
            sa.Column("key_dates", sa.JSON(), nullable=True),
            sa.Column("missing_sections", sa.JSON(), nullable=True),
            sa.Column("document_overview", sa.Text(), nullable=True),
            sa.Column("plain_english_summary", sa.Text(), nullable=True),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )

    if "audit_logs" not in existing_tables:
        op.create_table(
            "audit_logs",
            sa.Column("id", app.models.database_models.GUID(), nullable=False),
            sa.Column("document_id", app.models.database_models.GUID(), nullable=True),
            sa.Column("action", sa.Text(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )

    if "extracted_text" not in existing_tables:
        op.create_table(
            "extracted_text",
            sa.Column("id", app.models.database_models.GUID(), nullable=False),
            sa.Column("document_id", app.models.database_models.GUID(), nullable=False),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("method", sa.String(length=100), nullable=False),
            sa.Column("parsing_confidence", sa.Float(), server_default="1.0", nullable=False),
            sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )

    if "clauses" not in existing_tables:
        op.create_table(
            "clauses",
            sa.Column("id", app.models.database_models.GUID(), nullable=False),
            sa.Column("document_id", app.models.database_models.GUID(), nullable=False),
            sa.Column("clause_type", sa.String(length=100), nullable=False),
            sa.Column("clause_text", sa.Text(), nullable=False),
            sa.Column("embedding", app.models.database_models.VectorType(dim=768), nullable=True),
            sa.Column("confidence_score", sa.Float(), nullable=True),
            sa.Column("category", sa.String(length=255), nullable=True),
            sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )

    if "risk_flags" not in existing_tables:
        op.create_table(
            "risk_flags",
            sa.Column("id", app.models.database_models.GUID(), nullable=False),
            sa.Column("clause_id", app.models.database_models.GUID(), nullable=False),
            sa.Column("severity", sa.String(length=50), nullable=False),
            sa.Column("explanation", sa.Text(), nullable=False),
            sa.ForeignKeyConstraint(["clause_id"], ["clauses.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )

    if "compliance_checks" not in existing_tables:
        op.create_table(
            "compliance_checks",
            sa.Column("id", app.models.database_models.GUID(), nullable=False),
            sa.Column("document_id", app.models.database_models.GUID(), nullable=False),
            sa.Column("rule_set", sa.String(length=100), nullable=False),
            sa.Column("result", sa.Text(), nullable=False),
            sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )

    if "legal_references" not in existing_tables:
        op.create_table(
            "legal_references",
            sa.Column("id", app.models.database_models.GUID(), nullable=False),
            sa.Column("document_id", app.models.database_models.GUID(), nullable=False),
            sa.Column("source", sa.String(length=255), nullable=False),
            sa.Column("citation", sa.String(length=255), nullable=False),
            sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )

    if "reports" not in existing_tables:
        op.create_table(
            "reports",
            sa.Column("id", app.models.database_models.GUID(), nullable=False),
            sa.Column("document_id", app.models.database_models.GUID(), nullable=False),
            sa.Column("format", sa.String(length=50), nullable=False),
            sa.Column("file_url", sa.Text(), nullable=False),
            sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )

    if "notifications" not in existing_tables:
        op.create_table(
            "notifications",
            sa.Column("id", app.models.database_models.GUID(), nullable=False),
            sa.Column("user_id", app.models.database_models.GUID(), nullable=False),
            sa.Column("type", sa.String(length=100), nullable=False),
            sa.Column("read", sa.Boolean(), server_default=sa.text("false"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )

    if "automation_runs" not in existing_tables:
        op.create_table(
            "automation_runs",
            sa.Column("id", app.models.database_models.GUID(), nullable=False),
            sa.Column("document_id", app.models.database_models.GUID(), nullable=False),
            sa.Column("workflow_name", sa.String(length=255), nullable=False),
            sa.Column("status", sa.String(length=100), nullable=False),
            sa.Column("retry_count", sa.Integer(), server_default="0", nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )

    if "document_chunks" not in existing_tables:
        op.create_table(
            "document_chunks",
            sa.Column("id", app.models.database_models.GUID(), nullable=False),
            sa.Column("document_id", app.models.database_models.GUID(), nullable=False),
            sa.Column("chunk_text", sa.Text(), nullable=False),
            sa.Column("chunk_index", sa.Integer(), nullable=False),
            sa.Column("embedding", app.models.database_models.VectorType(dim=768), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )

    if "chat_messages" not in existing_tables:
        op.create_table(
            "chat_messages",
            sa.Column("id", app.models.database_models.GUID(), nullable=False),
            sa.Column("document_id", app.models.database_models.GUID(), nullable=False),
            sa.Column("user_id", app.models.database_models.GUID(), nullable=True),
            sa.Column("conversation_id", app.models.database_models.GUID(), nullable=False),
            sa.Column("role", sa.String(length=20), nullable=False),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("citations", sa.JSON(), nullable=True),
            sa.Column("confidence", sa.String(length=10), server_default="MEDIUM", nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )

    if "deep_extractions" not in existing_tables:
        op.create_table(
            "deep_extractions",
            sa.Column("id", app.models.database_models.GUID(), nullable=False),
            sa.Column("document_id", app.models.database_models.GUID(), nullable=False),
            sa.Column("deal_terms", sa.JSON(), nullable=True),
            sa.Column("obligations", sa.JSON(), nullable=True),
            sa.Column("risk_flags", sa.JSON(), nullable=True),
            sa.Column("missing_protections", sa.JSON(), nullable=True),
            sa.Column("redline_suggestions", sa.JSON(), nullable=True),
            sa.Column("executive_summary", sa.Text(), nullable=True),
            sa.Column("confidence", sa.String(length=10), server_default="MEDIUM", nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("document_id"),
        )

    if "clause_reviews" not in existing_tables:
        op.create_table(
            "clause_reviews",
            sa.Column("id", app.models.database_models.GUID(), nullable=False),
            sa.Column("clause_id", app.models.database_models.GUID(), nullable=False),
            sa.Column("document_id", app.models.database_models.GUID(), nullable=False),
            sa.Column("user_id", app.models.database_models.GUID(), nullable=False),
            sa.Column("decision", sa.String(length=50), nullable=False),
            sa.Column("note", sa.Text(), nullable=True),
            sa.Column("reviewed_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.ForeignKeyConstraint(["clause_id"], ["clauses.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )

    # Reconcile legacy SQL-migration indexes and column types when running over pre-existing DBs
    if not is_pg:
        return

    inspector = sa.inspect(conn)
    legacy_drops = [
        ("audit_logs", "idx_audit_logs_document_id_created_at"),
        ("automation_runs", "idx_automation_runs_doc_workflow"),
        ("chat_messages", "idx_chat_messages_conversation"),
        ("chat_messages", "idx_chat_messages_document"),
        ("clauses", "idx_clauses_document_id"),
        ("clauses", "idx_clauses_embedding"),
        ("deep_extractions", "idx_deep_extractions_document"),
        ("document_chunks", "idx_document_chunks_chunk_index"),
        ("document_chunks", "idx_document_chunks_document_id"),
        ("documents", "idx_documents_status"),
        ("documents", "idx_documents_user_id"),
        ("risk_flags", "idx_risk_flags_clause_id"),
    ]
    for tbl, idx in legacy_drops:
        if _has_index(inspector, tbl, idx):
            op.drop_index(op.f(idx), table_name=tbl)

    if "chat_messages" in existing_tables:
        op.alter_column(
            "chat_messages",
            "citations",
            existing_type=postgresql.JSONB(astext_type=sa.Text()),
            type_=sa.JSON(),
            existing_nullable=True,
            existing_server_default=sa.text("'[]'::jsonb"),
        )

    if "deep_extractions" in existing_tables:
        for col_name, default_sql in [
            ("deal_terms", "'{}'::jsonb"),
            ("obligations", "'[]'::jsonb"),
            ("risk_flags", "'[]'::jsonb"),
            ("missing_protections", "'[]'::jsonb"),
            ("redline_suggestions", "'[]'::jsonb"),
        ]:
            op.alter_column(
                "deep_extractions",
                col_name,
                existing_type=postgresql.JSONB(astext_type=sa.Text()),
                type_=sa.JSON(),
                existing_nullable=True,
                existing_server_default=sa.text(default_sql),
            )

    if "documents" in existing_tables:
        for col_name in ("parties", "key_dates", "missing_sections"):
            op.alter_column(
                "documents",
                col_name,
                existing_type=postgresql.JSONB(astext_type=sa.Text()),
                type_=sa.JSON(),
                existing_nullable=True,
            )

    if "extracted_text" in existing_tables:
        op.alter_column(
            "extracted_text",
            "parsing_confidence",
            existing_type=sa.DOUBLE_PRECISION(precision=53),
            nullable=False,
            existing_server_default=sa.text("1.0"),
        )

    if _has_fk(inspector, "users", "fk_users_auth"):
        op.drop_constraint(op.f("fk_users_auth"), "users", type_="foreignkey")


def downgrade() -> None:
    """Downgrade schema."""
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    if "clause_reviews" in inspector.get_table_names():
        op.drop_table("clause_reviews")
