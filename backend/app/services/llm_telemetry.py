"""
LLM call telemetry service.
Records sanitized per-call execution metadata (tier, fallback depth, latency,
token counts, estimated cost, success/error type) into llm_call_logs without
ever storing prompt text, document text, or raw model output.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.exc import OperationalError

from app.core import database
from app.core.config import settings
from app.core.tracing import get_trace_id
from app.models.database_models import LLMCallLog

logger = logging.getLogger(__name__)

# Conservative per-1M-token USD pricing lookup for cost estimation.
# Local Ollama and deterministic rule-based tiers cost $0.00.
_MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "claude-3-5-sonnet-20241022": (3.00, 15.00),
    "claude-3-5-haiku-20241022": (0.80, 4.00),
    "claude": (3.00, 15.00),
    "gemini-3.1-flash-lite": (0.075, 0.30),
    "gemini-2.5-flash": (0.075, 0.30),
    "gemini": (0.075, 0.30),
    "ollama": (0.0, 0.0),
    "rules": (0.0, 0.0),
}

_telemetry_state: ContextVar[dict[str, Any] | None] = ContextVar("llm_telemetry_state", default=None)
_active_token_usage: ContextVar[dict[str, int] | None] = ContextVar("llm_active_token_usage", default=None)
_default_bind_cooldown: dict[str, float] = {}


def _normalize_uuid(value: uuid.UUID | str | None) -> uuid.UUID | None:
    """Safely coerce a UUID or UUID string, returning None when empty or invalid."""
    if value is None:
        return None
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value).strip())
    except (ValueError, TypeError, AttributeError):
        return None


def estimate_call_cost_usd(
    tier: str,
    model: str | None = None,
    input_tokens: int = 0,
    output_tokens: int = 0,
) -> float:
    """Estimate call cost in USD from tier/model pricing and token counts."""
    normalized_tier = (tier or "").lower().strip()
    model_key = (model or "").lower().strip()
    in_rate, out_rate = _MODEL_PRICING_PER_1M.get(
        model_key,
        _MODEL_PRICING_PER_1M.get(normalized_tier, (0.0, 0.0)),
    )
    safe_in = max(0, int(input_tokens or 0))
    safe_out = max(0, int(output_tokens or 0))
    cost = (safe_in * in_rate + safe_out * out_rate) / 1_000_000.0
    return round(cost, 8)


@contextmanager
def telemetry_context(
    task: str | None = None,
    document_id: uuid.UUID | str | None = None,
    user_id: uuid.UUID | str | None = None,
    db_bind: Any = None,
    reset_chain: bool = False,
) -> Generator[dict[str, Any], None, None]:
    """
    Propagate request-level metadata and multi-tier fallback tracking into nested
    LLM calls within the current execution context.
    """
    parent = _telemetry_state.get() or {}
    state: dict[str, Any] = {
        "task": task or parent.get("task") or "llm_call",
        "document_id": document_id if document_id is not None else parent.get("document_id"),
        "user_id": user_id if user_id is not None else parent.get("user_id"),
        "db_bind": db_bind if db_bind is not None else parent.get("db_bind"),
        "attempted_tiers": [] if reset_chain else list(parent.get("attempted_tiers", [])),
    }
    token = _telemetry_state.set(state)
    try:
        yield state
    finally:
        _telemetry_state.reset(token)


def record_token_usage(input_tokens: int = 0, output_tokens: int = 0) -> None:
    """Attach token usage counts to the innermost active track_llm_call block."""
    usage = _active_token_usage.get()
    if usage is None:
        return
    try:
        usage["input_tokens"] = max(0, int(input_tokens or 0))
        usage["output_tokens"] = max(0, int(output_tokens or 0))
    except (TypeError, ValueError):
        pass


def mark_tier_attempted(tier: str) -> None:
    """Record a tier attempt on the active telemetry chain if not already recorded."""
    state = _telemetry_state.get()
    if not state or not tier:
        return
    attempted = state.setdefault("attempted_tiers", [])
    if not attempted or attempted[-1] != tier:
        attempted.append(tier)


def _resolve_target_bind(db_bind: Any = None) -> tuple[Any, str | None]:
    """Resolve SQLAlchemy Engine/Connection without leaving an open ORM session."""
    if db_bind is not None:
        return db_bind, None

    session = database.SessionLocal()
    try:
        bind = session.get_bind()
    finally:
        session.close()

    bind_key = str(getattr(bind, "url", "default"))
    retry_after = _default_bind_cooldown.get(bind_key, 0.0)
    if retry_after > time.monotonic():
        return None, bind_key
    return bind, bind_key


def _write_call_log(payload: dict[str, Any], db_bind: Any = None) -> None:
    """
    Persist a single LLMCallLog row via SQLAlchemy Core insert so caller ORM
    sessions and commit hooks remain completely untouched. Never raises into callers.
    """
    if not getattr(settings, "LLM_CALL_LOGGING", True):
        return

    bind_key: str | None = None
    try:
        target_bind, bind_key = _resolve_target_bind(db_bind=db_bind)
        if target_bind is None:
            return

        values = {
            "id": uuid.uuid4(),
            "request_id": (payload.get("request_id") or None),
            "document_id": _normalize_uuid(payload.get("document_id")),
            "user_id": _normalize_uuid(payload.get("user_id")),
            "task": str(payload.get("task") or "llm_call")[:64],
            "tier_used": str(payload.get("tier_used") or "unknown")[:32],
            "fallback_depth": max(0, min(3, int(payload.get("fallback_depth") or 0))),
            "attempted_tiers": list(payload.get("attempted_tiers") or []),
            "latency_ms": max(0, int(payload.get("latency_ms") or 0)),
            "input_tokens": max(0, int(payload.get("input_tokens") or 0)),
            "output_tokens": max(0, int(payload.get("output_tokens") or 0)),
            "est_cost_usd": payload.get("est_cost_usd"),
            "success": bool(payload.get("success", True)),
            "error_type": (str(payload["error_type"])[:128] if payload.get("error_type") else None),
            "created_at": datetime.now(UTC),
        }
        with target_bind.begin() as conn:
            conn.execute(LLMCallLog.__table__.insert().values(**values))
    except OperationalError as exc:
        if db_bind is None and bind_key is not None:
            _default_bind_cooldown[bind_key] = time.monotonic() + 60.0
        logger.debug("LLM telemetry write skipped (backend unreachable): %s", type(exc).__name__)
    except Exception as exc:
        logger.debug("LLM telemetry write skipped: %s", type(exc).__name__)


@contextmanager
def track_llm_call(
    tier: str,
    task: str | None = None,
    fallback_depth: int | None = None,
    attempted_tiers: list[str] | None = None,
    document_id: uuid.UUID | str | None = None,
    user_id: uuid.UUID | str | None = None,
    model: str | None = None,
) -> Generator[dict[str, Any], None, None]:
    """
    Context manager wrapping a single LLM transport or fallback execution.
    Measures latency and logs sanitized execution metadata on exit.
    Never raises telemetry errors and never captures prompt or document text.
    """
    state = _telemetry_state.get() or {}
    effective_task = task or state.get("task") or "llm_call"
    effective_doc = document_id if document_id is not None else state.get("document_id")
    effective_user = user_id if user_id is not None else state.get("user_id")
    db_bind = state.get("db_bind")

    prior_attempts = list(state.get("attempted_tiers", []))
    if attempted_tiers is not None:
        recorded_attempts = list(attempted_tiers)
        computed_depth = (
            fallback_depth
            if fallback_depth is not None
            else max(0, len(recorded_attempts) - 1)
        )
    else:
        recorded_attempts = prior_attempts + [tier]
        if state:
            state["attempted_tiers"] = list(recorded_attempts)
        computed_depth = (
            fallback_depth
            if fallback_depth is not None
            else min(3, len(prior_attempts))
        )

    usage_holder: dict[str, int] = {"input_tokens": 0, "output_tokens": 0}
    usage_token = _active_token_usage.set(usage_holder)
    start = time.perf_counter()
    success = True
    error_type: str | None = None

    try:
        yield usage_holder
    except Exception as exc:
        success = False
        error_type = type(exc).__name__[:128]
        raise
    finally:
        _active_token_usage.reset(usage_token)
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        in_tok = max(0, int(usage_holder.get("input_tokens") or 0))
        out_tok = max(0, int(usage_holder.get("output_tokens") or 0))
        cost = estimate_call_cost_usd(tier=tier, model=model, input_tokens=in_tok, output_tokens=out_tok)
        _write_call_log(
            {
                "request_id": get_trace_id(),
                "document_id": effective_doc,
                "user_id": effective_user,
                "task": effective_task,
                "tier_used": tier,
                "fallback_depth": computed_depth,
                "attempted_tiers": recorded_attempts,
                "latency_ms": elapsed_ms,
                "input_tokens": in_tok,
                "output_tokens": out_tok,
                "est_cost_usd": cost,
                "success": success,
                "error_type": error_type,
            },
            db_bind=db_bind,
        )


def record_rule_fallback(
    task: str | None = None,
    document_id: uuid.UUID | str | None = None,
    user_id: uuid.UUID | str | None = None,
) -> None:
    """Record execution falling back to deterministic rule-based parsing."""
    with track_llm_call(
        tier="rules",
        task=task,
        document_id=document_id,
        user_id=user_id,
        model="rules",
    ):
        return None
