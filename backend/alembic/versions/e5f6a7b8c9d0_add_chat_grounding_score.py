"""add_chat_grounding_score

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-12-09 21:15:00.000000

Adds nullable grounding_score float column to chat_messages for Phase 3
citation verification tracking. Per-citation fields live inside citations JSON.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import context, op

# revision identifiers, used by Alembic.
revision: str = "e5f6a7b8c9d0"
down_revision: str | Sequence[str] | None = "d4e5f6a7b8c9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add nullable chat_messages.grounding_score column if missing."""
    if context.is_offline_mode():
        op.add_column("chat_messages", sa.Column("grounding_score", sa.Float(), nullable=True))
        return

    conn = op.get_bind()
    inspector = sa.inspect(conn)
    existing_cols = {c["name"] for c in inspector.get_columns("chat_messages")}
    if "grounding_score" not in existing_cols:
        op.add_column("chat_messages", sa.Column("grounding_score", sa.Float(), nullable=True))


def downgrade() -> None:
    """Drop chat_messages.grounding_score column if present."""
    if context.is_offline_mode():
        op.drop_column("chat_messages", "grounding_score")
        return

    conn = op.get_bind()
    inspector = sa.inspect(conn)
    existing_cols = {c["name"] for c in inspector.get_columns("chat_messages")}
    if "grounding_score" in existing_cols:
        op.drop_column("chat_messages", "grounding_score")
