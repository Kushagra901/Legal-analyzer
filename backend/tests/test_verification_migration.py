"""
Tests for Phase 3 Alembic revision e5f6a7b8c9d0 (upgrade and downgrade).
Verifies chaining from d4e5f6a7b8c9 on isolated temporary SQLite databases.
"""

import os
import subprocess
import sys

from sqlalchemy import create_engine, inspect


def _run_alembic(args: list[str], db_url: str) -> subprocess.CompletedProcess[str]:
    """Execute alembic CLI cleanly against an isolated database URL."""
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


def test_phase3_migration_upgrade_and_downgrade(tmp_path):
    """Verify e5f6a7b8c9d0 upgrades cleanly from d4e5f6a7b8c9 and downgrades cleanly."""
    db_file = tmp_path / "phase3_migration.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    up_p2 = _run_alembic(["upgrade", "d4e5f6a7b8c9"], db_url)
    assert up_p2.returncode == 0, f"upgrade d4e5f6a7b8c9 failed:\n{up_p2.stdout}\n{up_p2.stderr}"

    up_head = _run_alembic(["upgrade", "head"], db_url)
    assert up_head.returncode == 0, f"upgrade head failed:\n{up_head.stdout}\n{up_head.stderr}"

    engine = create_engine(db_url)
    inspector = inspect(engine)
    cols = {c["name"]: c for c in inspector.get_columns("chat_messages")}
    assert "grounding_score" in cols
    assert cols["grounding_score"]["nullable"] is True
    engine.dispose()

    down = _run_alembic(["downgrade", "d4e5f6a7b8c9"], db_url)
    assert down.returncode == 0, f"downgrade failed:\n{down.stdout}\n{down.stderr}"

    engine = create_engine(db_url)
    inspector = inspect(engine)
    cols_after_down = {c["name"] for c in inspector.get_columns("chat_messages")}
    assert "grounding_score" not in cols_after_down
    assert "citations" in cols_after_down
    engine.dispose()

    reup = _run_alembic(["upgrade", "head"], db_url)
    assert reup.returncode == 0, f"re-upgrade failed:\n{reup.stdout}\n{reup.stderr}"
