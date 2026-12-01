"""add_error_message_and_key_terms

Revision ID: a1b2c3d4e5f6
Revises: 2e1482525d09
Create Date: 2026-10-17 12:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a1b2c3d4e5f6"
down_revision: str | Sequence[str] | None = "2e1482525d09"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema to add error_message and key_terms columns."""
    conn = op.get_bind()
    dialect_name = conn.dialect.name

    if dialect_name == "postgresql":
        conn.execute(sa.text("ALTER TABLE documents ADD COLUMN IF NOT EXISTS error_message TEXT;"))
        conn.execute(sa.text("ALTER TABLE documents ADD COLUMN IF NOT EXISTS key_terms JSONB;"))
    else:
        inspector = sa.inspect(conn)
        columns = [c["name"] for c in inspector.get_columns("documents")]
        if "error_message" not in columns:
            op.add_column("documents", sa.Column("error_message", sa.Text(), nullable=True))
        if "key_terms" not in columns:
            op.add_column("documents", sa.Column("key_terms", sa.JSON(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("documents", "key_terms")
    op.drop_column("documents", "error_message")
