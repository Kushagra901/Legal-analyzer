"""
Tests for Phase 2 Alembic revision d4e5f6a7b8c9 (upgrade and downgrade).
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


def test_phase2_migration_upgrade_and_downgrade(tmp_path):
    """Verify d4e5f6a7b8c9 upgrades cleanly from c3d4e5f6a7b8 and downgrades cleanly."""
    db_file = tmp_path / "phase2_migration.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    up = _run_alembic(["upgrade", "head"], db_url)
    assert up.returncode == 0, f"upgrade head failed:\n{up.stdout}\n{up.stderr}"

    engine = create_engine(db_url)
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    assert "llm_call_logs" in tables

    cols = {c["name"] for c in inspector.get_columns("llm_call_logs")}
    assert {
        "id",
        "request_id",
        "document_id",
        "user_id",
        "task",
        "tier_used",
        "fallback_depth",
        "attempted_tiers",
        "latency_ms",
        "input_tokens",
        "output_tokens",
        "est_cost_usd",
        "success",
        "error_type",
        "created_at",
    }.issubset(cols)

    indexes = {idx["name"] for idx in inspector.get_indexes("llm_call_logs")}
    assert {
        "ix_llm_call_logs_request_id",
        "ix_llm_call_logs_document_id",
        "ix_llm_call_logs_user_id",
        "ix_llm_call_logs_tier_used",
        "ix_llm_call_logs_created_at",
    }.issubset(indexes)
    engine.dispose()

    down = _run_alembic(["downgrade", "c3d4e5f6a7b8"], db_url)
    assert down.returncode == 0, f"downgrade failed:\n{down.stdout}\n{down.stderr}"

    engine = create_engine(db_url)
    inspector = inspect(engine)
    tables_after_down = set(inspector.get_table_names())
    assert "llm_call_logs" not in tables_after_down
    assert "clause_explanations" in tables_after_down
    engine.dispose()

    reup = _run_alembic(["upgrade", "head"], db_url)
    assert reup.returncode == 0, f"re-upgrade failed:\n{reup.stdout}\n{reup.stderr}"
