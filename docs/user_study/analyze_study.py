"""
Analyzer for the counterbalanced non-lawyer comprehension user study (`docs/user_study/`).

Reads a CSV matching results_template.csv (`participant_id,order_group,passage_id,condition,
score,max_score,time_seconds,clarity_rating,notes`), computes per-condition accuracy and
timing summaries, paired within-subject differences (`treatment_plain - control_legal`), and
paired 95% bootstrap confidence intervals, while always reporting exact sample size (n).
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import random
import statistics
from pathlib import Path
from typing import Any


def _mean(vals: list[float]) -> float | None:
    """Return arithmetic mean or None for empty input."""
    return round(sum(vals) / len(vals), 4) if vals else None


def _stdev(vals: list[float]) -> float | None:
    """Return sample standard deviation or None when fewer than 2 values exist."""
    return round(statistics.stdev(vals), 4) if len(vals) >= 2 else None


def _bootstrap_mean_ci(
    deltas: list[float],
    n_resamples: int = 2000,
    seed: int = 42,
) -> dict[str, float] | None:
    """Compute seeded 95% percentile bootstrap CI on paired participant differences."""
    n = len(deltas)
    if n < 2:
        return None
    rng = random.Random(seed)
    means: list[float] = []
    for _ in range(n_resamples):
        sample = [deltas[rng.randrange(n)] for _ in range(n)]
        means.append(sum(sample) / n)
    means.sort()
    low_idx = max(0, int(math.floor(0.025 * len(means))))
    high_idx = min(len(means) - 1, int(math.ceil(0.975 * len(means))) - 1)
    return {
        "mean_delta": round(sum(deltas) / n, 4),
        "ci_low": round(means[low_idx], 4),
        "ci_high": round(means[high_idx], 4),
        "resamples": n_resamples,
    }


def analyze_csv(csv_path: Path) -> dict[str, Any]:
    """Parse study CSV rows and compute per-condition and paired metrics."""
    rows: list[dict[str, str]] = []
    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            pid = (row.get("participant_id") or "").strip()
            cond = (row.get("condition") or "").strip()
            if pid and cond:
                rows.append(row)

    participants = sorted({r["participant_id"].strip() for r in rows})
    if not rows:
        return {
            "participants_n": 0,
            "rows_n": 0,
            "status": "empty_dataset",
            "note": "No completed study rows found. Report 0 participants without claims.",
        }

    by_cond: dict[str, dict[str, list[float]]] = {}
    paired: dict[str, dict[str, dict[str, float]]] = {}

    for row in rows:
        pid = row["participant_id"].strip()
        cond = row["condition"].strip()
        score = float(row["score"])
        max_score = float(row["max_score"])
        accuracy = score / max_score if max_score > 0 else 0.0
        time_sec = float(row["time_seconds"])

        bucket = by_cond.setdefault(cond, {"accuracy": [], "time_seconds": [], "clarity": []})
        bucket["accuracy"].append(accuracy)
        bucket["time_seconds"].append(time_sec)
        if (row.get("clarity_rating") or "").strip():
            bucket["clarity"].append(float(row["clarity_rating"]))

        paired.setdefault(pid, {})[cond] = {
            "accuracy": accuracy,
            "time_seconds": time_sec,
        }

    conditions_summary = {
        cond: {
            "rows_n": len(vals["accuracy"]),
            "accuracy_mean": _mean(vals["accuracy"]),
            "accuracy_median": round(statistics.median(vals["accuracy"]), 4),
            "accuracy_sd": _stdev(vals["accuracy"]),
            "time_seconds_mean": _mean(vals["time_seconds"]),
            "time_seconds_median": round(statistics.median(vals["time_seconds"]), 4),
            "time_seconds_sd": _stdev(vals["time_seconds"]),
            "clarity_mean": _mean(vals["clarity"]),
        }
        for cond, vals in sorted(by_cond.items())
    }

    acc_deltas: list[float] = []
    time_deltas: list[float] = []
    for pdata in paired.values():
        if "treatment_plain" in pdata and "control_legal" in pdata:
            acc_deltas.append(pdata["treatment_plain"]["accuracy"] - pdata["control_legal"]["accuracy"])
            time_deltas.append(pdata["treatment_plain"]["time_seconds"] - pdata["control_legal"]["time_seconds"])

    warnings: list[str] = []
    if len(participants) < 15:
        warnings.append(
            f"Small exploratory sample (n={len(participants)} participants); interpret differences cautiously and do not generalize broadly."
        )

    return {
        "participants_n": len(participants),
        "paired_n": len(acc_deltas),
        "rows_n": len(rows),
        "conditions": conditions_summary,
        "paired_treatment_minus_control": {
            "accuracy_delta_ci95": _bootstrap_mean_ci(acc_deltas),
            "time_seconds_delta_ci95": _bootstrap_mean_ci(time_deltas),
        },
        "caveats": warnings,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Analyze Legal Analyzer user study results CSV.")
    parser.add_argument(
        "--input",
        type=Path,
        default=Path(__file__).resolve().parent / "results_template.csv",
        help="Path to study CSV file.",
    )
    args = parser.parse_args()
    summary = analyze_csv(args.input)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
