"""add_llm_call_logs_and_tsv

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-12-09 20:00:00.000000

Adds the llm_call_logs telemetry table with indexes and conditional Supabase RLS
policies, plus PostgreSQL-only generated tsvector + GIN index on document_chunks.
"""

from collections.abc import Sequence

import sqlalchemy as sa

import app.models.database_models
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d4e5f6a7b8c9"
down_revision: str | Sequence[str] | None = "c3d4e5f6a7b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _has_index(inspector: sa.Inspector, table_name: str, index_name: str) -> bool:
    """Return True if index_name exists on table_name."""
    return any(idx["name"] == index_name for idx in inspector.get_indexes(table_name))


def upgrade() -> None:
    """Create llm_call_logs table and Postgres full-text tsvector index."""
    conn = op.get_bind()
    dialect_name = conn.dialect.name
    inspector = sa.inspect(conn)
    existing_tables = set(inspector.get_table_names())

    # 1. llm_call_logs table (cross-dialect)
    if "llm_call_logs" not in existing_tables:
        op.create_table(
            "llm_call_logs",
            sa.Column("id", app.models.database_models.GUID(), nullable=False),
            sa.Column("request_id", sa.String(length=128), nullable=True),
            sa.Column("document_id", app.models.database_models.GUID(), nullable=True),
            sa.Column("user_id", app.models.database_models.GUID(), nullable=True),
            sa.Column("task", sa.String(length=64), nullable=False),
            sa.Column("tier_used", sa.String(length=32), nullable=False),
            sa.Column("fallback_depth", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("attempted_tiers", sa.JSON(), nullable=False),
            sa.Column("latency_ms", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("input_tokens", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("output_tokens", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("est_cost_usd", sa.Float(), nullable=True),
            sa.Column("success", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("error_type", sa.String(length=128), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )

    inspector = sa.inspect(conn)
    for idx_name, cols in [
        ("ix_llm_call_logs_request_id", ["request_id"]),
        ("ix_llm_call_logs_document_id", ["document_id"]),
        ("ix_llm_call_logs_user_id", ["user_id"]),
        ("ix_llm_call_logs_tier_used", ["tier_used"]),
        ("ix_llm_call_logs_created_at", ["created_at"]),
    ]:
        if not _has_index(inspector, "llm_call_logs", idx_name):
            op.create_index(op.f(idx_name), "llm_call_logs", cols, unique=False)

    # 2. PostgreSQL-only full-text tsvector + GIN index on document_chunks, and RLS
    if dialect_name == "postgresql":
        chunk_cols = {c["name"] for c in inspector.get_columns("document_chunks")}
        if "tsv" not in chunk_cols:
            conn.execute(
                sa.text(
                    "ALTER TABLE public.document_chunks "
                    "ADD COLUMN IF NOT EXISTS tsv tsvector "
                    "GENERATED ALWAYS AS (to_tsvector('english', coalesce(chunk_text, ''))) STORED;"
                )
            )
        conn.execute(
            sa.text(
                "CREATE INDEX IF NOT EXISTS ix_document_chunks_tsv_gin "
                "ON public.document_chunks USING GIN (tsv);"
            )
        )

        conn.execute(sa.text("ALTER TABLE public.llm_call_logs ENABLE ROW LEVEL SECURITY;"))

        has_anon = conn.execute(sa.text("SELECT 1 FROM pg_roles WHERE rolname = 'anon'")).scalar()
        if has_anon:
            conn.execute(sa.text("REVOKE ALL ON public.llm_call_logs FROM anon;"))

        has_auth = conn.execute(sa.text("SELECT 1 FROM pg_namespace WHERE nspname = 'auth'")).scalar()
        if has_auth:
            conn.execute(
                sa.text("""
                    DROP POLICY IF EXISTS llm_call_logs_owner_or_admin ON public.llm_call_logs;
                    CREATE POLICY llm_call_logs_owner_or_admin ON public.llm_call_logs
                        FOR SELECT TO authenticated
                        USING (
                            user_id = auth.uid()
                            OR EXISTS (
                                SELECT 1 FROM public.users u
                                WHERE u.id = auth.uid() AND u.role = 'admin'
                            )
                        );
                """)
            )


def downgrade() -> None:
    """Revert Postgres tsv column/index, RLS policies, and llm_call_logs table."""
    conn = op.get_bind()
    dialect_name = conn.dialect.name
    inspector = sa.inspect(conn)

    if dialect_name == "postgresql":
        has_auth = conn.execute(sa.text("SELECT 1 FROM pg_namespace WHERE nspname = 'auth'")).scalar()
        if has_auth:
            conn.execute(
                sa.text("DROP POLICY IF EXISTS llm_call_logs_owner_or_admin ON public.llm_call_logs;")
            )

        conn.execute(sa.text("DROP INDEX IF EXISTS public.ix_document_chunks_tsv_gin;"))
        chunk_cols = {c["name"] for c in inspector.get_columns("document_chunks")}
        if "tsv" in chunk_cols:
            conn.execute(sa.text("ALTER TABLE public.document_chunks DROP COLUMN IF EXISTS tsv;"))

    existing_tables = set(inspector.get_table_names())
    if "llm_call_logs" in existing_tables:
        for idx_name in (
            "ix_llm_call_logs_created_at",
            "ix_llm_call_logs_tier_used",
            "ix_llm_call_logs_user_id",
            "ix_llm_call_logs_document_id",
            "ix_llm_call_logs_request_id",
        ):
            if _has_index(inspector, "llm_call_logs", idx_name):
                op.drop_index(op.f(idx_name), table_name="llm_call_logs")
        op.drop_table("llm_call_logs")
