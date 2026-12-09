"""
Retrieval and abstention evaluation metrics for Legal Analyzer (Phase 2).
Implements the Appendix E span overlap rule, Recall@k, MRR, nDCG@10,
exact ROC AUC for abstention scoring, best F1 threshold sweep, and latency percentiles.
"""

from __future__ import annotations

import math
import random
from typing import Any


def is_chunk_hit(
    chunk_span: tuple[int, int],
    gold_span: tuple[int, int],
    overlap_threshold: float = 0.5,
) -> bool:
    """
    Return True when chunk_span [cs, ce) hits gold_span [gs, ge) per Appendix E:
        overlap >= overlap_threshold * (ge - gs) OR overlap >= overlap_threshold * (ce - cs).
    Zero-length or inverted spans safely return False.
    """
    cs, ce = int(chunk_span[0]), int(chunk_span[1])
    gs, ge = int(gold_span[0]), int(gold_span[1])
    chunk_len = ce - cs
    gold_len = ge - gs
    if chunk_len <= 0 or gold_len <= 0:
        return False

    overlap = max(0, min(ce, ge) - max(cs, gs))
    if overlap <= 0:
        return False
    return overlap >= (overlap_threshold * gold_len) or overlap >= (overlap_threshold * chunk_len)


def chunk_hits_any_gold(
    chunk_span: tuple[int | None, int | None],
    gold_spans: list[tuple[int, int]],
    overlap_threshold: float = 0.5,
) -> bool:
    """Return True if chunk_span satisfies is_chunk_hit for at least one gold span."""
    if chunk_span[0] is None or chunk_span[1] is None or not gold_spans:
        return False
    span = (int(chunk_span[0]), int(chunk_span[1]))
    return any(is_chunk_hit(span, g_span, overlap_threshold=overlap_threshold) for g_span in gold_spans)


def recall_at_k(
    retrieved_spans: list[tuple[int | None, int | None]],
    gold_spans: list[tuple[int, int]],
    k: int,
    overlap_threshold: float = 0.5,
) -> float:
    """
    Compute Recall@k as the fraction of gold spans hit by at least one chunk in retrieved_spans[:k].
    Returns 0.0 when gold_spans is empty or k <= 0.
    """
    if not gold_spans or k <= 0 or not retrieved_spans:
        return 0.0

    top_spans = [
        (int(s[0]), int(s[1]))
        for s in retrieved_spans[:k]
        if s[0] is not None and s[1] is not None
    ]
    if not top_spans:
        return 0.0

    matched_gold = 0
    for g_span in gold_spans:
        if any(is_chunk_hit(c_span, g_span, overlap_threshold=overlap_threshold) for c_span in top_spans):
            matched_gold += 1
    return matched_gold / len(gold_spans)


def reciprocal_rank(
    retrieved_spans: list[tuple[int | None, int | None]],
    gold_spans: list[tuple[int, int]],
    k: int | None = None,
    overlap_threshold: float = 0.5,
) -> float:
    """Return 1 / rank (1-indexed) of the first chunk hitting any gold span, else 0.0."""
    if not gold_spans or not retrieved_spans:
        return 0.0
    limit = retrieved_spans if k is None else retrieved_spans[: max(0, k)]
    for rank_idx, c_span in enumerate(limit, start=1):
        if chunk_hits_any_gold(c_span, gold_spans, overlap_threshold=overlap_threshold):
            return 1.0 / rank_idx
    return 0.0


def ndcg_at_k(
    retrieved_spans: list[tuple[int | None, int | None]],
    gold_spans: list[tuple[int, int]],
    k: int = 10,
    all_candidate_spans: list[tuple[int | None, int | None]] | None = None,
    overlap_threshold: float = 0.5,
) -> float:
    """
    Compute binary-relevance nDCG@k with DCG / IDCG normalized against the total
    number of relevant chunks available (guaranteed within [0.0, 1.0]).
    """
    if not gold_spans or k <= 0 or not retrieved_spans:
        return 0.0

    dcg = 0.0
    hits_in_top_k = 0
    for rank_idx, c_span in enumerate(retrieved_spans[:k], start=1):
        if chunk_hits_any_gold(c_span, gold_spans, overlap_threshold=overlap_threshold):
            hits_in_top_k += 1
            dcg += 1.0 / math.log2(rank_idx + 1)

    if dcg == 0.0:
        return 0.0

    if all_candidate_spans is not None:
        total_rel = sum(
            1
            for c_span in all_candidate_spans
            if chunk_hits_any_gold(c_span, gold_spans, overlap_threshold=overlap_threshold)
        )
    else:
        total_rel = sum(
            1
            for c_span in retrieved_spans
            if chunk_hits_any_gold(c_span, gold_spans, overlap_threshold=overlap_threshold)
        )

    ideal_count = min(k, max(total_rel, hits_in_top_k, len(gold_spans)))
    idcg = sum(1.0 / math.log2(rank_idx + 1) for rank_idx in range(1, ideal_count + 1))
    if idcg <= 0.0:
        return 0.0
    return min(1.0, dcg / idcg)


def compute_auroc(scores_and_labels: list[tuple[float, bool]]) -> float | None:
    """
    Compute exact AUROC using pairwise Wilcoxon-Mann-Whitney probability:
        P(score_pos > score_neg) + 0.5 * P(score_pos == score_neg).
    Returns None if fewer than one positive or one negative example exists.
    """
    positives = [float(s) for s, label in scores_and_labels if label]
    negatives = [float(s) for s, label in scores_and_labels if not label]
    if not positives or not negatives:
        return None

    wins = 0.0
    for pos in positives:
        for neg in negatives:
            if pos > neg:
                wins += 1.0
            elif pos == neg:
                wins += 0.5
    return wins / (len(positives) * len(negatives))


def compute_abstention_metrics(scores_and_labels: list[tuple[float, bool]]) -> dict[str, Any]:
    """
    Evaluate how well top retrieval score separates answerable (True) vs unanswerable (False)
    queries, sweeping candidate thresholds to maximize F1 for answerable detection.
    """
    auroc = compute_auroc(scores_and_labels)
    positives = sum(1 for _, label in scores_and_labels if label)
    negatives = len(scores_and_labels) - positives
    if auroc is None:
        return {
            "auroc": None,
            "best_threshold": None,
            "precision": None,
            "recall": None,
            "f1": None,
            "answerable_count": positives,
            "unanswerable_count": negatives,
        }

    thresholds = sorted({float(score) for score, _ in scores_and_labels})
    best_f1 = -1.0
    best_stats: dict[str, Any] = {}

    for threshold in thresholds:
        tp = sum(1 for score, label in scores_and_labels if label and float(score) >= threshold)
        fp = sum(1 for score, label in scores_and_labels if not label and float(score) >= threshold)
        fn = positives - tp
        precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
        if f1 > best_f1:
            best_f1 = f1
            best_stats = {
                "best_threshold": round(threshold, 6),
                "precision": round(precision, 4),
                "recall": round(recall, 4),
                "f1": round(f1, 4),
            }

    return {
        "auroc": round(auroc, 4),
        **best_stats,
        "answerable_count": positives,
        "unanswerable_count": negatives,
    }


def percentile_ms(values: list[float], q: float) -> float:
    """Compute nearest-rank percentile for latency measurements in milliseconds."""
    if not values:
        return 0.0
    ordered = sorted(max(0.0, float(v)) for v in values)
    if len(ordered) == 1:
        return round(ordered[0], 4)
    rank = max(1, math.ceil(q * len(ordered)))
    idx = min(len(ordered) - 1, rank - 1)
    return round(ordered[idx], 4)


def _per_query_ir_scores(record: dict[str, Any]) -> tuple[float, float, float]:
    """Compute (recall_at_5, mrr, ndcg_at_10) for one answerable query record."""
    retrieved_spans = record.get("retrieved_spans", [])
    gold_spans = [tuple(g) for g in record.get("gold_spans", [])]
    all_spans = record.get("all_candidate_spans")
    return (
        recall_at_k(retrieved_spans, gold_spans, k=5),
        reciprocal_rank(retrieved_spans, gold_spans),
        ndcg_at_k(retrieved_spans, gold_spans, k=10, all_candidate_spans=all_spans),
    )


def paired_bootstrap_ci(
    baseline_vals: list[float],
    candidate_vals: list[float],
    n_boot: int = 2000,
    seed: int = 42,
    alpha: float = 0.05,
) -> dict[str, Any]:
    """
    Compute deterministic paired bootstrap 95% confidence interval for
    candidate - baseline over aligned per-query measurements.
    """
    if len(baseline_vals) != len(candidate_vals):
        raise ValueError("baseline_vals and candidate_vals must have equal length.")
    n = len(baseline_vals)
    if n == 0:
        return {
            "n": 0,
            "n_boot": n_boot,
            "seed": seed,
            "mean_baseline": 0.0,
            "mean_candidate": 0.0,
            "mean_diff": 0.0,
            "ci_low": 0.0,
            "ci_high": 0.0,
            "excludes_zero": False,
        }

    diffs = [float(b) - float(a) for a, b in zip(baseline_vals, candidate_vals, strict=True)]
    observed_diff = sum(diffs) / n
    mean_base = sum(float(a) for a in baseline_vals) / n
    mean_cand = sum(float(b) for b in candidate_vals) / n

    rng = random.Random(seed)
    boot_means: list[float] = []
    for _ in range(n_boot):
        total = 0.0
        for _ in range(n):
            total += diffs[rng.randrange(n)]
        boot_means.append(total / n)
    boot_means.sort()

    low_idx = max(0, min(n_boot - 1, int((alpha / 2.0) * (n_boot - 1))))
    high_idx = max(0, min(n_boot - 1, int((1.0 - alpha / 2.0) * (n_boot - 1))))
    ci_low = boot_means[low_idx]
    ci_high = boot_means[high_idx]
    return {
        "n": n,
        "n_boot": n_boot,
        "seed": seed,
        "mean_baseline": round(mean_base, 4),
        "mean_candidate": round(mean_cand, 4),
        "mean_diff": round(observed_diff, 4),
        "ci_low": round(ci_low, 4),
        "ci_high": round(ci_high, 4),
        "excludes_zero": bool(ci_low > 0.0 or ci_high < 0.0),
    }


def paired_retrieval_bootstrap(
    baseline_records: list[dict[str, Any]],
    candidate_records: list[dict[str, Any]],
    n_boot: int = 2000,
    seed: int = 42,
) -> dict[str, Any]:
    """
    Pair answerable queries between baseline (dense) and candidate (hybrid) runs
    and compute 95% bootstrap CIs for Recall@5, MRR, and nDCG@10 differences.
    """
    base_by_id = {
        str(r.get("id", idx)): r
        for idx, r in enumerate(baseline_records)
        if r.get("answerable") and r.get("gold_spans")
    }
    cand_by_id = {
        str(r.get("id", idx)): r
        for idx, r in enumerate(candidate_records)
        if r.get("answerable") and r.get("gold_spans")
    }
    common_ids = [qid for qid in base_by_id if qid in cand_by_id]

    base_r5, base_mrr, base_ndcg = [], [], []
    cand_r5, cand_mrr, cand_ndcg = [], [], []
    for qid in common_ids:
        b_r5, b_mrr, b_ndcg = _per_query_ir_scores(base_by_id[qid])
        c_r5, c_mrr, c_ndcg = _per_query_ir_scores(cand_by_id[qid])
        base_r5.append(b_r5)
        base_mrr.append(b_mrr)
        base_ndcg.append(b_ndcg)
        cand_r5.append(c_r5)
        cand_mrr.append(c_mrr)
        cand_ndcg.append(c_ndcg)

    return {
        "n_answerable": len(common_ids),
        "n_boot": n_boot,
        "seed": seed,
        "recall_at_5": paired_bootstrap_ci(base_r5, cand_r5, n_boot=n_boot, seed=seed),
        "mrr": paired_bootstrap_ci(base_mrr, cand_mrr, n_boot=n_boot, seed=seed),
        "ndcg_at_10": paired_bootstrap_ci(base_ndcg, cand_ndcg, n_boot=n_boot, seed=seed),
    }


def aggregate_retrieval_results(
    query_records: list[dict[str, Any]],
) -> dict[str, Any]:
    """
    Aggregate per-query retrieval outputs into standard Phase 2 summary metrics:
    Recall@3, @5, @8, MRR, nDCG@10 (across answerable queries), dual abstention
    AUROCs (mode score + dense top-chunk similarity), and latency p50/p95 ms.
    """
    answerable = [q for q in query_records if q.get("answerable") and q.get("gold_spans")]
    latencies = [float(q.get("latency_ms", 0.0)) for q in query_records]

    if answerable:
        r3_vals: list[float] = []
        r5_vals: list[float] = []
        r8_vals: list[float] = []
        mrr_vals: list[float] = []
        ndcg10_vals: list[float] = []
        for q in answerable:
            retrieved_spans = q.get("retrieved_spans", [])
            gold_spans = [tuple(g) for g in q.get("gold_spans", [])]
            all_spans = q.get("all_candidate_spans")
            r3_vals.append(recall_at_k(retrieved_spans, gold_spans, k=3))
            r5_vals.append(recall_at_k(retrieved_spans, gold_spans, k=5))
            r8_vals.append(recall_at_k(retrieved_spans, gold_spans, k=8))
            mrr_vals.append(reciprocal_rank(retrieved_spans, gold_spans))
            ndcg10_vals.append(
                ndcg_at_k(retrieved_spans, gold_spans, k=10, all_candidate_spans=all_spans)
            )
        n = len(answerable)
        retrieval_summary = {
            "answerable_queries": n,
            "recall_at_3": round(sum(r3_vals) / n, 4),
            "recall_at_5": round(sum(r5_vals) / n, 4),
            "recall_at_8": round(sum(r8_vals) / n, 4),
            "mrr": round(sum(mrr_vals) / n, 4),
            "ndcg_at_10": round(sum(ndcg10_vals) / n, 4),
        }
    else:
        retrieval_summary = {
            "answerable_queries": 0,
            "recall_at_3": 0.0,
            "recall_at_5": 0.0,
            "recall_at_8": 0.0,
            "mrr": 0.0,
            "ndcg_at_10": 0.0,
        }

    abstention_pairs = [
        (float(q.get("top_score", 0.0)), bool(q.get("answerable", False)))
        for q in query_records
        if q.get("top_score") is not None
    ]
    abstention_summary = compute_abstention_metrics(abstention_pairs)

    dense_signal_pairs = [
        (
            float(q["dense_top_score"] if q.get("dense_top_score") is not None else q.get("top_score", 0.0)),
            bool(q.get("answerable", False)),
        )
        for q in query_records
        if q.get("dense_top_score") is not None or q.get("top_score") is not None
    ]
    abstention_dense_summary = compute_abstention_metrics(dense_signal_pairs)

    return {
        **retrieval_summary,
        "total_queries": len(query_records),
        "abstention": abstention_summary,
        "abstention_dense_signal": abstention_dense_summary,
        "latency_ms": {
            "p50": percentile_ms(latencies, 0.50),
            "p95": percentile_ms(latencies, 0.95),
        },
    }
