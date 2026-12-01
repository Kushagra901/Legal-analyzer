"""add_updated_at_timestamps

Revision ID: 744b28978125
Revises: 791aa19f3d22
Create Date: 2026-10-09 19:28:09.069690

"""
from collections.abc import Sequence

import pgvector.sqlalchemy
import sqlalchemy as sa

import app.models.database_models
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "744b28978125"
down_revision: str | Sequence[str] | None = "791aa19f3d22"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema idempotently."""
    conn = op.get_bind()
    inspector = sa.inspect(conn)

    for table_name in ("clause_reviews", "clauses", "documents"):
        cols = {c["name"] for c in inspector.get_columns(table_name)}
        if "updated_at" not in cols:
            op.add_column(
                table_name,
                sa.Column(
                    "updated_at",
                    sa.DateTime(timezone=True),
                    server_default=sa.func.now(),
                    nullable=False,
                ),
            )

    if conn.dialect.name == "postgresql":
        op.alter_column(
            "clauses",
            "embedding",
            existing_type=pgvector.sqlalchemy.Vector(dim=1536),
            type_=app.models.database_models.VectorType(dim=768),
            existing_nullable=True,
        )


def downgrade() -> None:
    """Downgrade schema."""
    conn = op.get_bind()
    op.drop_column("documents", "updated_at")
    if conn.dialect.name == "postgresql":
        op.alter_column(
            "clauses",
            "embedding",
            existing_type=app.models.database_models.VectorType(dim=768),
            type_=pgvector.sqlalchemy.Vector(dim=1536),
            existing_nullable=True,
        )
    op.drop_column("clauses", "updated_at")
    op.drop_column("clause_reviews", "updated_at")
