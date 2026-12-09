"""
Tests for Phase 1 Alembic revision c3d4e5f6a7b8 (upgrade and downgrade).
Runs strictly against isolated temporary SQLite databases.
"""

import os
import subprocess
import sys

from sqlalchemy import create_engine, inspect


def _run_alembic(args: list[str], db_url: str) -> subprocess.CompletedProcess[str]:
    """Execute alembic CLI against an isolated local database URL."""
    env = os.environ.copy()
    env["DATABASE_URL"] = db_url
    env["ENVIRONMENT"] = "testing"
    backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    alembic_exe = os.path.join(os.path.dirname(sys.executable), "alembic")
    return subprocess.run(
        [alembic_exe, *args],
        cwd=backend_dir,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_phase1_migration_upgrade_and_downgrade(tmp_path):
    """Verify c3d4e5f6a7b8 upgrades cleanly from b2c3d4e5f6a7 and downgrades back cleanly."""
    db_file = tmp_path / "phase1_migration.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    up = _run_alembic(["upgrade", "head"], db_url)
    assert up.returncode == 0, f"upgrade head failed:\n{up.stdout}\n{up.stderr}"

    engine = create_engine(db_url)
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    assert {"clause_explanations", "explanation_feedback"}.issubset(tables)

    clause_cols = {c["name"] for c in inspector.get_columns("clauses")}
    assert {"start_char", "end_char", "offset_confidence"}.issubset(clause_cols)

    ce_indexes = {idx["name"] for idx in inspector.get_indexes("clause_explanations")}
    assert {
        "ix_clause_explanations_document_id",
        "ix_clause_explanations_clause_id",
        "ix_clause_explanations_source_hash",
    }.issubset(ce_indexes)

    ef_indexes = {idx["name"] for idx in inspector.get_indexes("explanation_feedback")}
    assert {
        "ix_explanation_feedback_explanation_id",
        "ix_explanation_feedback_user_id",
    }.issubset(ef_indexes)
    engine.dispose()

    down = _run_alembic(["downgrade", "b2c3d4e5f6a7"], db_url)
    assert down.returncode == 0, f"downgrade failed:\n{down.stdout}\n{down.stderr}"

    engine = create_engine(db_url)
    inspector = inspect(engine)
    tables_after_down = set(inspector.get_table_names())
    assert "clause_explanations" not in tables_after_down
    assert "explanation_feedback" not in tables_after_down
    clause_cols_after = {c["name"] for c in inspector.get_columns("clauses")}
    assert not ({"start_char", "end_char", "offset_confidence"} & clause_cols_after)
    engine.dispose()

    reup = _run_alembic(["upgrade", "head"], db_url)
    assert reup.returncode == 0, f"re-upgrade failed:\n{reup.stdout}\n{reup.stderr}"
