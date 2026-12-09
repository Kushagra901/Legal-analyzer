"""add_clause_explanations_and_offsets

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-12-03 10:45:00.000000

Adds nullable character offset columns to clauses and creates clause_explanations
and explanation_feedback tables with FK indexes and conditional Supabase RLS policies.
"""

from collections.abc import Sequence

import sqlalchemy as sa

import app.models.database_models
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c3d4e5f6a7b8"
down_revision: str | Sequence[str] | None = "b2c3d4e5f6a7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _has_index(inspector: sa.Inspector, table_name: str, index_name: str) -> bool:
    """Return True if index_name exists on table_name."""
    return any(idx["name"] == index_name for idx in inspector.get_indexes(table_name))


def upgrade() -> None:
    """Add clause offset columns and comprehension tables cleanly."""
    conn = op.get_bind()
    dialect_name = conn.dialect.name
    inspector = sa.inspect(conn)

    # 1. Nullable source span offset columns on clauses
    clause_cols = {c["name"] for c in inspector.get_columns("clauses")}
    if "start_char" not in clause_cols:
        op.add_column("clauses", sa.Column("start_char", sa.Integer(), nullable=True))
    if "end_char" not in clause_cols:
        op.add_column("clauses", sa.Column("end_char", sa.Integer(), nullable=True))
    if "offset_confidence" not in clause_cols:
        op.add_column("clauses", sa.Column("offset_confidence", sa.String(length=16), nullable=True))

    existing_tables = set(inspector.get_table_names())

    # 2. clause_explanations table
    if "clause_explanations" not in existing_tables:
        op.create_table(
            "clause_explanations",
            sa.Column("id", app.models.database_models.GUID(), nullable=False),
            sa.Column("document_id", app.models.database_models.GUID(), nullable=False),
            sa.Column("clause_id", app.models.database_models.GUID(), nullable=False),
            sa.Column("language", sa.String(length=16), nullable=False, server_default="en"),
            sa.Column("explanation_text", sa.Text(), nullable=False),
            sa.Column("sentences", sa.JSON(), nullable=False),
            sa.Column("glossary", sa.JSON(), nullable=False),
            sa.Column("faithfulness_score", sa.Float(), nullable=False, server_default="0"),
            sa.Column("faithfulness_status", sa.String(length=16), nullable=False, server_default="unverified"),
            sa.Column("generator_tier", sa.String(length=16), nullable=False),
            sa.Column("judge_tier", sa.String(length=16), nullable=True),
            sa.Column("source_hash", sa.String(length=64), nullable=False),
            sa.Column("reading_grade_source", sa.Float(), nullable=True),
            sa.Column("reading_grade_explained", sa.Float(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["clause_id"], ["clauses.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("clause_id", "language", name="uq_clause_explanations_clause_language"),
        )

    inspector = sa.inspect(conn)
    for idx_name, cols in [
        ("ix_clause_explanations_document_id", ["document_id"]),
        ("ix_clause_explanations_clause_id", ["clause_id"]),
        ("ix_clause_explanations_source_hash", ["source_hash"]),
    ]:
        if not _has_index(inspector, "clause_explanations", idx_name):
            op.create_index(op.f(idx_name), "clause_explanations", cols, unique=False)

    # 3. explanation_feedback table
    if "explanation_feedback" not in existing_tables:
        op.create_table(
            "explanation_feedback",
            sa.Column("id", app.models.database_models.GUID(), nullable=False),
            sa.Column("explanation_id", app.models.database_models.GUID(), nullable=False),
            sa.Column("user_id", app.models.database_models.GUID(), nullable=False),
            sa.Column("helpful", sa.Boolean(), nullable=False),
            sa.Column("comment", sa.String(length=500), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.ForeignKeyConstraint(["explanation_id"], ["clause_explanations.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )

    inspector = sa.inspect(conn)
    for idx_name, cols in [
        ("ix_explanation_feedback_explanation_id", ["explanation_id"]),
        ("ix_explanation_feedback_user_id", ["user_id"]),
    ]:
        if not _has_index(inspector, "explanation_feedback", idx_name):
            op.create_index(op.f(idx_name), "explanation_feedback", cols, unique=False)

    # 4. PostgreSQL RLS and anon revocation matching b2c3d4e5f6a7
    if dialect_name == "postgresql":
        for tbl in ("clause_explanations", "explanation_feedback"):
            conn.execute(sa.text(f"ALTER TABLE public.{tbl} ENABLE ROW LEVEL SECURITY;"))

        has_anon = conn.execute(sa.text("SELECT 1 FROM pg_roles WHERE rolname = 'anon'")).scalar()
        if has_anon:
            for tbl in ("clause_explanations", "explanation_feedback"):
                conn.execute(sa.text(f"REVOKE ALL ON public.{tbl} FROM anon;"))

        has_auth = conn.execute(sa.text("SELECT 1 FROM pg_namespace WHERE nspname = 'auth'")).scalar()
        if has_auth:
            conn.execute(sa.text("""
                DROP POLICY IF EXISTS clause_explanations_doc_owner ON public.clause_explanations;
                CREATE POLICY clause_explanations_doc_owner ON public.clause_explanations
                    FOR ALL TO authenticated
                    USING (EXISTS (SELECT 1 FROM public.documents d WHERE d.id = clause_explanations.document_id AND d.user_id = auth.uid()))
                    WITH CHECK (EXISTS (SELECT 1 FROM public.documents d WHERE d.id = clause_explanations.document_id AND d.user_id = auth.uid()));

                DROP POLICY IF EXISTS explanation_feedback_owner ON public.explanation_feedback;
                CREATE POLICY explanation_feedback_owner ON public.explanation_feedback
                    FOR ALL TO authenticated
                    USING (
                        user_id = auth.uid()
                        AND EXISTS (
                            SELECT 1 FROM public.clause_explanations ce
                            JOIN public.documents d ON d.id = ce.document_id
                            WHERE ce.id = explanation_feedback.explanation_id AND d.user_id = auth.uid()
                        )
                    )
                    WITH CHECK (
                        user_id = auth.uid()
                        AND EXISTS (
                            SELECT 1 FROM public.clause_explanations ce
                            JOIN public.documents d ON d.id = ce.document_id
                            WHERE ce.id = explanation_feedback.explanation_id AND d.user_id = auth.uid()
                        )
                    );
            """))


def downgrade() -> None:
    """Revert explanation_feedback, clause_explanations, and clause offset columns."""
    conn = op.get_bind()
    dialect_name = conn.dialect.name
    inspector = sa.inspect(conn)

    if dialect_name == "postgresql":
        has_auth = conn.execute(sa.text("SELECT 1 FROM pg_namespace WHERE nspname = 'auth'")).scalar()
        if has_auth:
            conn.execute(sa.text("DROP POLICY IF EXISTS explanation_feedback_owner ON public.explanation_feedback;"))
            conn.execute(sa.text("DROP POLICY IF EXISTS clause_explanations_doc_owner ON public.clause_explanations;"))

    existing_tables = set(inspector.get_table_names())
    if "explanation_feedback" in existing_tables:
        for idx_name in ("ix_explanation_feedback_user_id", "ix_explanation_feedback_explanation_id"):
            if _has_index(inspector, "explanation_feedback", idx_name):
                op.drop_index(op.f(idx_name), table_name="explanation_feedback")
        op.drop_table("explanation_feedback")

    if "clause_explanations" in existing_tables:
        for idx_name in (
            "ix_clause_explanations_source_hash",
            "ix_clause_explanations_clause_id",
            "ix_clause_explanations_document_id",
        ):
            if _has_index(inspector, "clause_explanations", idx_name):
                op.drop_index(op.f(idx_name), table_name="clause_explanations")
        op.drop_table("clause_explanations")

    clause_cols = {c["name"] for c in inspector.get_columns("clauses")}
    for col_name in ("offset_confidence", "end_char", "start_char"):
        if col_name in clause_cols:
            op.drop_column("clauses", col_name)
