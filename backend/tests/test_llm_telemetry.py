"""
Unit and integration tests for LLM telemetry recording, fallback depth tracking,
privacy (no stored prompt or contract text), non-raising persistence, and admin stats RBAC.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.auth import get_current_user
from app.core.config import settings
from app.core.database import Base, get_db
from app.core.tracing import clear_trace_id, set_trace_id
from app.main import app
from app.models.database_models import LLMCallLog, Organization, User
from app.services.llm_service import LLMService
from app.services.llm_telemetry import telemetry_context


@pytest.fixture()
def telemetry_db():
    """Isolated SQLite :memory: engine and session factory for telemetry tests."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = SessionLocal()
    try:
        yield engine, db
    finally:
        db.close()
        engine.dispose()


def test_llm_telemetry_records_fallback_depth_tokens_and_no_raw_text(telemetry_db):
    """Fallback chain records depth=1 on secondary tier and stores zero prompt/doc text."""
    engine, db = telemetry_db
    secret_contract_text = "CONFIDENTIAL_PARTY_ACME_CORP_DO_NOT_LOG"
    valid_gemini_payload = {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {
                            "text": json.dumps(
                                {
                                    "summary": "Summary",
                                    "document_overview": "Overview",
                                    "plain_english_summary": "Plain",
                                    "parties": ["Acme"],
                                    "key_dates": {},
                                    "missing_sections": [],
                                    "safety_score": 80,
                                    "risk_level": "LOW",
                                    "clauses": [
                                        {
                                            "clause_type": "Governing Law",
                                            "clause_text": "Governed by Delaware law.",
                                            "severity": "LOW",
                                            "explanation": "Standard clause.",
                                        }
                                    ],
                                    "citations": [],
                                    "recommendations": [],
                                }
                            )
                        }
                    ]
                }
            }
        ],
        "usageMetadata": {"promptTokenCount": 320, "candidatesTokenCount": 95},
    }

    svc = LLMService()
    svc.anthropic_api_key = "fake-claude-key"
    svc.gemini_api_key = "fake-gemini-key"
    svc.api_key = "fake-gemini-key"

    set_trace_id("req-telemetry-001")
    try:
        with (
            telemetry_context(db_bind=engine),
            patch("app.services.ollama_service.OllamaService.check_health", return_value=False),
            patch.object(
                svc,
                "_execute_claude_request",
                side_effect=RuntimeError(f"upstream failed on {secret_contract_text}"),
            ),
            patch.object(svc, "_execute_gemini_request", return_value=valid_gemini_payload),
        ):
            result = svc.analyze_contract(secret_contract_text)
    finally:
        clear_trace_id()

    assert result["risk_level"] in {"LOW", "MEDIUM", "HIGH"}

    rows = db.query(LLMCallLog).order_by(LLMCallLog.fallback_depth.asc()).all()
    assert len(rows) == 2

    first, second = rows[0], rows[1]
    assert first.tier_used == "claude"
    assert first.fallback_depth == 0
    assert first.attempted_tiers == ["claude"]
    assert first.success is False
    assert first.error_type == "RuntimeError"
    assert first.request_id == "req-telemetry-001"

    assert second.tier_used == "gemini"
    assert second.fallback_depth == 1
    assert second.attempted_tiers == ["claude", "gemini"]
    assert second.success is True
    assert second.input_tokens == 320
    assert second.output_tokens == 95
    assert second.est_cost_usd is not None and second.est_cost_usd > 0
    assert second.latency_ms >= 0

    for row in rows:
        serialized = json.dumps(
            {
                "task": row.task,
                "tier_used": row.tier_used,
                "error_type": row.error_type,
                "attempted_tiers": row.attempted_tiers,
                "request_id": row.request_id,
            }
        )
        assert secret_contract_text not in serialized
        assert "CONFIDENTIAL_PARTY_ACME" not in serialized


def test_llm_telemetry_never_raises_on_db_failure_and_respects_flag(telemetry_db, monkeypatch):
    """Telemetry write failures are swallowed cleanly and LLM_CALL_LOGGING=False writes 0 rows."""
    engine, db = telemetry_db
    svc = LLMService()
    svc.gemini_api_key = "fake-gemini-key"
    svc.api_key = "fake-gemini-key"

    gemini_ok = {
        "candidates": [{"content": {"parts": [{"text": json.dumps({"ok": True})}]}}],
        "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5},
    }

    with (
        patch("app.services.llm_telemetry.database.SessionLocal", side_effect=RuntimeError("DB down")),
        patch.object(svc, "_execute_gemini_request", return_value=gemini_ok),
    ):
        res = svc._call_gemini("sys", "user", {}, "fake-gemini-key")
    assert res == {"ok": True}

    monkeypatch.setattr(settings, "LLM_CALL_LOGGING", False)
    with (
        telemetry_context(db_bind=engine),
        patch.object(svc, "_execute_gemini_request", return_value=gemini_ok),
    ):
        res_off = svc._call_gemini("sys", "user", {}, "fake-gemini-key")
    assert res_off == {"ok": True}
    assert db.query(LLMCallLog).count() == 0


def test_llm_stats_admin_endpoint_rbac_and_aggregation():
    """GET /api/v1/admin/llm-stats enforces admin role and computes accurate rollups."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = SessionLocal()

    org = Organization(id=uuid.uuid4(), name="Telemetry Org")
    member_user = User(id=uuid.uuid4(), email="member@example.com", role="member", org_id=org.id)
    admin_user = User(id=uuid.uuid4(), email="admin@example.com", role="admin", org_id=org.id)
    db.add_all([org, member_user, admin_user])

    now = datetime.now(UTC)
    db.add_all(
        [
            LLMCallLog(
                task="analyze",
                tier_used="gemini",
                fallback_depth=0,
                attempted_tiers=["gemini"],
                latency_ms=200,
                input_tokens=1000,
                output_tokens=200,
                est_cost_usd=0.000135,
                success=True,
                created_at=now - timedelta(hours=2),
            ),
            LLMCallLog(
                task="explain",
                tier_used="ollama",
                fallback_depth=1,
                attempted_tiers=["gemini", "ollama"],
                latency_ms=800,
                input_tokens=400,
                output_tokens=100,
                est_cost_usd=0.0,
                success=True,
                created_at=now - timedelta(days=1),
            ),
            LLMCallLog(
                task="chat",
                tier_used="rules",
                fallback_depth=2,
                attempted_tiers=["claude", "gemini", "rules"],
                latency_ms=10,
                input_tokens=0,
                output_tokens=0,
                est_cost_usd=0.0,
                success=False,
                error_type="TimeoutException",
                created_at=now - timedelta(days=3),
            ),
            LLMCallLog(
                task="analyze",
                tier_used="claude",
                fallback_depth=0,
                attempted_tiers=["claude"],
                latency_ms=5000,
                input_tokens=9999,
                output_tokens=9999,
                est_cost_usd=1.0,
                success=True,
                created_at=now - timedelta(days=20),
            ),
        ]
    )
    db.commit()

    active_user = [member_user]

    def _override_db():
        try:
            yield db
        finally:
            pass

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user] = lambda: active_user[0]

    try:
        with TestClient(app) as client:
            unauth_overrides = dict(app.dependency_overrides)
            del app.dependency_overrides[get_current_user]
            unauth_resp = client.get("/api/v1/admin/llm-stats?days=7")
            assert unauth_resp.status_code == 401
            app.dependency_overrides = unauth_overrides

            forbidden_resp = client.get("/api/v1/admin/llm-stats?days=7")
            assert forbidden_resp.status_code == 403

            active_user[0] = admin_user
            admin_resp = client.get("/api/v1/admin/llm-stats?days=7")
            assert admin_resp.status_code == 200
            data = admin_resp.json()

            assert data["days"] == 7
            assert data["total_calls"] == 3
            assert data["success_rate"] == pytest.approx(2 / 3, abs=0.001)
            assert data["fallback_rate"] == pytest.approx(2 / 3, abs=0.001)
            assert data["by_tier"]["gemini"] == 1
            assert data["by_tier"]["ollama"] == 1
            assert data["by_tier"]["rules"] == 1
            assert data["by_tier"]["claude"] == 0
            assert data["tokens"] == {"input": 1400, "output": 300}
            assert data["latency_ms"]["p50"] == 200
            assert data["latency_ms"]["p95"] == 800
            assert data["est_cost_usd"] == pytest.approx(0.000135, abs=1e-6)
    finally:
        app.dependency_overrides.clear()
        db.close()
        engine.dispose()
