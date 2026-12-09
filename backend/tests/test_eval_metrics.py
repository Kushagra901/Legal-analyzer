"""
Unit tests for Phase 2 retrieval and abstention evaluation metrics (Section 7.2 C).
Every expected number is computed by hand cleanly.
"""

from __future__ import annotations

import math

import pytest

from evals.metrics import (
    aggregate_retrieval_results,
    compute_abstention_metrics,
    compute_auroc,
    is_chunk_hit,
    ndcg_at_k,
    paired_bootstrap_ci,
    paired_retrieval_bootstrap,
    percentile_ms,
    recall_at_k,
    reciprocal_rank,
)
from evals.run_retrieval_eval import check_thresholds


def test_is_chunk_hit_appendix_e_edge_cases():
    """Verify 50% gold overlap OR 50% chunk overlap rules and boundary conditions."""
    # Exact overlap: 100/100 >= 50% -> True
    assert is_chunk_hit((100, 200), (100, 200)) is True
    # Small gold inside big chunk: overlap=100 >= 0.5 * 100 gold_len -> True
    assert is_chunk_hit((0, 800), (200, 300)) is True
    assert is_chunk_hit((0, 800), (200, 280)) is True
    # Boundary miss: gold=(200, 300) (len 100), chunk=(0, 240) -> overlap=40 < 50 and 40 < 120 -> False
    assert is_chunk_hit((0, 240), (200, 300)) is False
    # Exact 50% threshold on chunk length: chunk=(0, 100), gold=(50, 300) -> overlap=50 >= 0.5 * 100 -> True
    assert is_chunk_hit((0, 100), (50, 300)) is True
    # Invalid / empty spans -> False
    assert is_chunk_hit((10, 10), (10, 50)) is False
    assert is_chunk_hit((0, 100), (200, 300)) is False


def test_recall_mrr_and_ndcg_hand_computed():
    """Verify Recall@k, MRR, and nDCG@10 match hand-derived values."""
    gold = [(100, 200), (500, 600)]
    # Rank 1 misses, rank 2 hits gold[0], rank 3 misses, rank 4 hits gold[1]
    retrieved = [(0, 50), (100, 200), (300, 350), (500, 600)]

    assert recall_at_k(retrieved, gold, k=1) == pytest.approx(0.0)
    assert recall_at_k(retrieved, gold, k=3) == pytest.approx(0.5)
    assert recall_at_k(retrieved, gold, k=5) == pytest.approx(1.0)
    assert reciprocal_rank(retrieved, gold) == pytest.approx(0.5)  # 1 / 2

    # DCG@10 = 1/log2(2+1) + 1/log2(4+1); IDCG@10 (2 relevant) = 1/log2(2) + 1/log2(3)
    expected_dcg = (1.0 / math.log2(3)) + (1.0 / math.log2(5))
    expected_idcg = (1.0 / math.log2(2)) + (1.0 / math.log2(3))
    expected_ndcg = expected_dcg / expected_idcg
    assert ndcg_at_k(retrieved, gold, k=10) == pytest.approx(expected_ndcg, rel=1e-6)


def test_auroc_and_abstention_threshold_sweep():
    """Verify exact Wilcoxon-Mann-Whitney AUROC and best F1 threshold selection."""
    # Perfect separation
    perfect = [(0.9, True), (0.8, True), (0.2, False), (0.1, False)]
    assert compute_auroc(perfect) == pytest.approx(1.0)
    stats = compute_abstention_metrics(perfect)
    assert stats["auroc"] == pytest.approx(1.0)
    assert stats["precision"] == pytest.approx(1.0)
    assert stats["recall"] == pytest.approx(1.0)
    assert stats["f1"] == pytest.approx(1.0)

    # Partial overlap: pos={0.8, 0.4}, neg={0.6, 0.2}
    # Pairwise comparisons: (0.8>0.6, 0.8>0.2, 0.4<0.6, 0.4>0.2) => 3 / 4 = 0.75
    mixed = [(0.8, True), (0.6, False), (0.4, True), (0.2, False)]
    assert compute_auroc(mixed) == pytest.approx(0.75)

    # Single-class edge case -> None safely
    assert compute_auroc([(0.8, True)]) is None


def test_latency_percentiles_and_aggregate_eval_summary():
    """Verify percentile calculations and combined aggregate_retrieval_results output."""
    assert percentile_ms([], 0.95) == 0.0
    assert percentile_ms([10.0, 20.0, 30.0, 40.0, 100.0], 0.50) == pytest.approx(30.0)
    assert percentile_ms([10.0, 20.0, 30.0, 40.0, 100.0], 0.95) == pytest.approx(100.0)

    records = [
        {
            "id": "q1",
            "answerable": True,
            "gold_spans": [(0, 100)],
            "retrieved_spans": [(0, 100), (200, 300)],
            "top_score": 0.032,
            "dense_top_score": 0.92,
            "latency_ms": 12.0,
        },
        {
            "id": "q2",
            "answerable": False,
            "gold_spans": [],
            "retrieved_spans": [(0, 100)],
            "top_score": 0.035,
            "dense_top_score": 0.35,
            "latency_ms": 8.0,
        },
    ]
    summary = aggregate_retrieval_results(records)
    assert summary["answerable_queries"] == 1
    assert summary["total_queries"] == 2
    assert summary["recall_at_5"] == pytest.approx(1.0)
    assert summary["mrr"] == pytest.approx(1.0)
    # Mode score (RRF) flips order here (0.032 < 0.035 -> AUROC 0.0) while dense top-chunk signal stays 1.0
    assert summary["abstention"]["auroc"] == pytest.approx(0.0)
    assert summary["abstention_dense_signal"]["auroc"] == pytest.approx(1.0)
    assert summary["latency_ms"]["p50"] == pytest.approx(8.0)
    assert summary["latency_ms"]["p95"] == pytest.approx(12.0)


def test_paired_bootstrap_ci_and_retrieval_bootstrap():
    """Verify deterministic 95% bootstrap CI bounds on positive gain vs mixed/empty inputs."""
    assert paired_bootstrap_ci([], [])["n"] == 0

    base = [0.0, 0.5, 0.0, 0.5, 0.0, 0.5, 0.0, 0.5]
    cand = [0.5, 1.0, 0.5, 1.0, 0.5, 1.0, 0.5, 1.0]
    gain_ci = paired_bootstrap_ci(base, cand, n_boot=500, seed=42)
    assert gain_ci["mean_diff"] == pytest.approx(0.5)
    assert gain_ci["ci_low"] == pytest.approx(0.5)
    assert gain_ci["ci_high"] == pytest.approx(0.5)
    assert gain_ci["excludes_zero"] is True

    # Deterministic repeatability on identical seed with variance across items
    base_v = [1.0, 0.0, 1.0, 0.0, 0.5, 0.5, 1.0, 0.0]
    cand_v = [0.0, 1.0, 0.0, 1.0, 0.5, 0.5, 1.0, 0.0]
    ci_1 = paired_bootstrap_ci(base_v, cand_v, n_boot=500, seed=42)
    ci_2 = paired_bootstrap_ci(base_v, cand_v, n_boot=500, seed=42)
    assert ci_1 == ci_2
    assert ci_1["ci_low"] <= ci_1["mean_diff"] <= ci_1["ci_high"]
    assert ci_1["excludes_zero"] is False

    dense_recs = [
        {"id": "q1", "answerable": True, "gold_spans": [(0, 100)], "retrieved_spans": [(500, 600), (0, 100)]},
        {"id": "q2", "answerable": False, "gold_spans": [], "retrieved_spans": [(0, 100)]},
    ]
    hybrid_recs = [
        {"id": "q1", "answerable": True, "gold_spans": [(0, 100)], "retrieved_spans": [(0, 100), (500, 600)]},
        {"id": "q2", "answerable": False, "gold_spans": [], "retrieved_spans": [(0, 100)]},
    ]
    paired = paired_retrieval_bootstrap(dense_recs, hybrid_recs, n_boot=200, seed=42)
    assert paired["n_answerable"] == 1
    assert paired["mrr"]["mean_diff"] == pytest.approx(0.5)
    assert paired["recall_at_5"]["mean_diff"] == pytest.approx(0.0)


def test_ci_thresholds_pass_and_fail_on_deliberate_regression(tmp_path):
    """Offline CI threshold checker passes on baseline and fails on deliberate drop."""
    thresholds_file = tmp_path / "thresholds.yaml"
    thresholds_file.write_text(
        'tolerance: 0.02\nchecks:\n  "A:dense":\n    min_recall_at_5: 0.60\n    min_mrr: 0.50\n    min_ndcg_at_10: 0.50\n    max_p95_ms: 250.0\n',
        encoding="utf-8",
    )
    passing_report = {
        "matrix": {
            "A:dense": {
                "recall_at_5": 0.61,
                "mrr": 0.52,
                "ndcg_at_10": 0.51,
                "latency_ms": {"p95": 4.0},
            }
        }
    }
    assert check_thresholds(passing_report, thresholds_file) == []

    regressed_report = {
        "matrix": {
            "A:dense": {
                "recall_at_5": 0.45,
                "mrr": 0.52,
                "ndcg_at_10": 0.51,
                "latency_ms": {"p95": 4.0},
            }
        }
    }
    failures = check_thresholds(regressed_report, thresholds_file)
    assert len(failures) == 1
    assert "recall_at_5" in failures[0]
