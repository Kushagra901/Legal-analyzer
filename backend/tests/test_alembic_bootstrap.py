"""Test clean-slate Alembic migration bootstrap from empty database to head."""

import os
import subprocess
import sys

from sqlalchemy import create_engine, inspect


def test_alembic_clean_bootstrap_to_head(tmp_path):
    """
    Verify `alembic upgrade head` executes cleanly on a brand-new database
    and creates all core, analytics, and updated schema tables/columns.
    """
    db_file = tmp_path / "fresh_bootstrap.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    env = os.environ.copy()
    env["DATABASE_URL"] = db_url
    env["ENVIRONMENT"] = "testing"

    backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    alembic_exe = os.path.join(os.path.dirname(sys.executable), "alembic")

    result = subprocess.run(
        [alembic_exe, "upgrade", "head"],
        cwd=backend_dir,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, f"Alembic failed:\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"

    engine = create_engine(db_url)
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())

    expected_tables = {
        "organizations",
        "users",
        "documents",
        "extracted_text",
        "clauses",
        "risk_flags",
        "compliance_checks",
        "legal_references",
        "reports",
        "notifications",
        "audit_logs",
        "automation_runs",
        "clause_reviews",
        "document_chunks",
        "chat_messages",
        "deep_extractions",
        "dim_document_types",
        "dim_clause_categories",
        "dim_risk_levels",
        "dim_dates",
        "fact_document_analyses",
        "fact_clause_risks",
        "dim_documents_scd2",
        "alembic_version",
    }
    missing = expected_tables - tables
    assert not missing, f"Missing tables after clean alembic upgrade head: {missing}"

    doc_cols = {c["name"] for c in inspector.get_columns("documents")}
    assert {"error_message", "key_terms", "storage_path", "updated_at"}.issubset(doc_cols)
    engine.dispose()
