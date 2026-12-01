"""unique_document_chunk_index

Revision ID: 2e1482525d09
Revises: 744b28978125
Create Date: 2026-10-10 20:56:05.196797

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "2e1482525d09"
down_revision: str | Sequence[str] | None = "744b28978125"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    conn = op.get_bind()
    # Deduplicate existing records prior to applying the unique constraint
    if conn.dialect.name == "postgresql":
        conn.execute(
            sa.text(
                """
                DELETE FROM document_chunks a
                USING document_chunks b
                WHERE a.ctid < b.ctid
                  AND a.document_id = b.document_id
                  AND a.chunk_index = b.chunk_index;
                """
            )
        )
    elif conn.dialect.name == "sqlite":
        conn.execute(
            sa.text(
                """
                DELETE FROM document_chunks
                WHERE rowid NOT IN (
                    SELECT max(rowid)
                    FROM document_chunks
                    GROUP BY document_id, chunk_index
                );
                """
            )
        )

    inspector = sa.inspect(conn)
    existing_uqs = {uc["name"] for uc in inspector.get_unique_constraints("document_chunks")}
    if "uq_document_chunk_index" not in existing_uqs:
        if conn.dialect.name == "sqlite":
            with op.batch_alter_table("document_chunks") as batch_op:
                batch_op.create_unique_constraint(
                    "uq_document_chunk_index", ["document_id", "chunk_index"]
                )
        else:
            op.create_unique_constraint(
                "uq_document_chunk_index", "document_chunks", ["document_id", "chunk_index"]
            )


def downgrade() -> None:
    """Downgrade schema."""
    conn = op.get_bind()
    if conn.dialect.name == "sqlite":
        with op.batch_alter_table("document_chunks") as batch_op:
            batch_op.drop_constraint("uq_document_chunk_index", type_="unique")
    else:
        op.drop_constraint("uq_document_chunk_index", "document_chunks", type_="unique")
    # ### end Alembic commands ###
