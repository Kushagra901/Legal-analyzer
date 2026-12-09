"""
Administration metrics router.
Exposes aggregated LLM telemetry metrics for admin visibility.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.v1.routers.admin import require_admin
from app.core.database import get_db
from app.core.limiter import limiter
from app.models.database_models import ExplanationFeedback, LLMCallLog, User

router = APIRouter()

TRACKED_TIERS = ("claude", "gemini", "ollama", "rules")


class LatencyPercentiles(BaseModel):
    """P50 and P95 latency summary in milliseconds."""

    p50: int = Field(default=0)
    p95: int = Field(default=0)


class TokenTotals(BaseModel):
    """Aggregated token usage across LLM calls."""

    input: int = Field(default=0)
    output: int = Field(default=0)


class LLMStatsResponse(BaseModel):
    """Aggregated telemetry statistics matching Appendix C.3."""

    days: int
    total_calls: int
    success_rate: float
    by_tier: dict[str, int]
    fallback_rate: float
    latency_ms: LatencyPercentiles
    tokens: TokenTotals
    est_cost_usd: float


class ExplanationFeedbackSummaryResponse(BaseModel):
    """Aggregated Clear vs Unclear counts across explanation_feedback rows."""

    total: int = Field(default=0)
    helpful: int = Field(default=0)
    not_helpful: int = Field(default=0)


def _percentile(sorted_values: list[int], q: float) -> int:
    """Compute nearest-rank percentile on a non-empty sorted list of ints."""
    if not sorted_values:
        return 0
    if len(sorted_values) == 1:
        return int(sorted_values[0])
    rank = max(1, math.ceil(q * len(sorted_values)))
    idx = min(len(sorted_values) - 1, rank - 1)
    return int(sorted_values[idx])


@router.get("/llm-stats", response_model=LLMStatsResponse)
@limiter.limit("30/minute")
def get_llm_stats(
    request: Request,
    days: int = Query(default=7, ge=1, le=90, description="Lookback window in days"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
) -> LLMStatsResponse:
    """
    Retrieve aggregated LLM tier usage, fallback rate, latency percentiles,
    token counts, and estimated spend over the requested trailing window.
    """
    cutoff = datetime.now(UTC) - timedelta(days=days)
    rows = db.query(LLMCallLog).filter(LLMCallLog.created_at >= cutoff).all()

    total_calls = len(rows)
    by_tier: dict[str, int] = dict.fromkeys(TRACKED_TIERS, 0)
    if total_calls == 0:
        return LLMStatsResponse(
            days=days,
            total_calls=0,
            success_rate=0.0,
            by_tier=by_tier,
            fallback_rate=0.0,
            latency_ms=LatencyPercentiles(p50=0, p95=0),
            tokens=TokenTotals(input=0, output=0),
            est_cost_usd=0.0,
        )

    success_count = 0
    fallback_count = 0
    latencies: list[int] = []
    input_tokens = 0
    output_tokens = 0
    total_cost = 0.0

    for row in rows:
        tier_key = (row.tier_used or "unknown").lower().strip()
        by_tier[tier_key] = by_tier.get(tier_key, 0) + 1
        if row.success:
            success_count += 1
        if (row.fallback_depth or 0) > 0:
            fallback_count += 1
        latencies.append(max(0, int(row.latency_ms or 0)))
        input_tokens += max(0, int(row.input_tokens or 0))
        output_tokens += max(0, int(row.output_tokens or 0))
        total_cost += float(row.est_cost_usd or 0.0)

    latencies.sort()
    return LLMStatsResponse(
        days=days,
        total_calls=total_calls,
        success_rate=round(success_count / total_calls, 4),
        by_tier=by_tier,
        fallback_rate=round(fallback_count / total_calls, 4),
        latency_ms=LatencyPercentiles(
            p50=_percentile(latencies, 0.50),
            p95=_percentile(latencies, 0.95),
        ),
        tokens=TokenTotals(input=input_tokens, output=output_tokens),
        est_cost_usd=round(total_cost, 6),
    )


@router.get("/explanation-feedback-summary", response_model=ExplanationFeedbackSummaryResponse)
@limiter.limit("30/minute")
def get_explanation_feedback_summary(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
) -> ExplanationFeedbackSummaryResponse:
    """Return aggregate Clear (helpful=True) vs Unclear (helpful=False) feedback counts."""
    total = db.query(ExplanationFeedback).count()
    helpful = (
        db.query(ExplanationFeedback)
        .filter(ExplanationFeedback.helpful.is_(True))
        .count()
    )
    return ExplanationFeedbackSummaryResponse(
        total=total,
        helpful=helpful,
        not_helpful=max(0, total - helpful),
    )
