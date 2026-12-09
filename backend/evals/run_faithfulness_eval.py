"""
Faithfulness fault-set evaluation runner (Phase 3 Task 3.7).

Compares deterministic L1-only checks against L1 + L2 judge on explain_faults.jsonl
(development set of 12 faults, 8 controls). Offline runs report 'L1 only'; --live
enables the L2 judge when an active tier is configured (e.g., local Ollama or Claude).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import settings
from app.services.faithfulness_service import FaithfulnessService
from app.services.llm_service import LLMService

DEFAULT_DATASET_PATH = BACKEND_DIR / "evals" / "datasets" / "explain_faults.jsonl"
DEFAULT_REPORT_PATH = BACKEND_DIR / "evals" / "reports" / "faithfulness_eval.json"

L2_PREREQUISITES_DOC = (
    "Live L2 faithfulness judge requires an active LLM tier distinct from generator_tier: "
    "for example local Ollama (OLLAMA_BASE_URL + OLLAMA_MODEL), ANTHROPIC_API_KEY, or GEMINI_API_KEY."
)


def evaluate_explain_faults(
    dataset_path: Path,
    live: bool = False,
    generator_tier: str = "gemini",
    llm_service: LLMService | None = None,
) -> dict[str, Any]:
    """Run L1 only and optionally L1 + L2 judge evaluation on explain_faults.jsonl."""
    llm = llm_service or LLMService()
    faithfulness = FaithfulnessService(llm_service=llm)
    available_judge_tiers = faithfulness._available_tiers_excluding(generator_tier)

    if live and not available_judge_tiers:
        raise RuntimeError(
            f"Cannot run --live faithfulness judge evaluation (generator_tier={generator_tier!r}): "
            f"no distinct judge tier available. {L2_PREREQUISITES_DOC}"
        )

    items = [json.loads(line) for line in dataset_path.read_text(encoding="utf-8").splitlines() if line.strip()]

    l1_faults_total = 0
    l1_faults_caught = 0
    l1_controls_total = 0
    l1_false_pos = 0
    l1_failures: list[str] = []

    l2_faults_caught = 0
    l2_false_pos = 0
    l2_failures: list[str] = []
    l2_tiers_used: set[str] = set()

    old_judge_flag = settings.FAITHFULNESS_JUDGE_ENABLED
    try:
        for item in items:
            cid = str(item.get("id") or "unknown")
            kind = str(item.get("kind") or "fault").lower().strip()
            clause_text = str(item.get("clause_text") or item.get("source_quote") or "")
            sent_payload = [
                {
                    "idx": 0,
                    "text": str(item.get("sentence") or ""),
                    "source_quote": str(item.get("source_quote") or ""),
                    "source_start": 0,
                    "source_end": len(str(item.get("source_quote") or "")),
                    "link_method": "exact",
                }
            ]

            settings.FAITHFULNESS_JUDGE_ENABLED = False
            res_l1 = faithfulness.evaluate_explanation(clause_text, sent_payload, generator_tier=generator_tier)
            caught_l1 = res_l1["sentences"][0]["faithfulness"] != "supported"

            if kind == "fault":
                l1_faults_total += 1
                if caught_l1:
                    l1_faults_caught += 1
                else:
                    l1_failures.append(f"L1 missed {cid} ({item.get('fault_type')})")
            else:
                l1_controls_total += 1
                if caught_l1:
                    l1_false_pos += 1
                    l1_failures.append(f"L1 false positive {cid}: {res_l1['sentences'][0]['issues']}")

            if live:
                settings.FAITHFULNESS_JUDGE_ENABLED = True
                res_l2 = faithfulness.evaluate_explanation(clause_text, sent_payload, generator_tier=generator_tier)
                if res_l2.get("judge_tier"):
                    l2_tiers_used.add(str(res_l2["judge_tier"]))
                caught_l2 = res_l2["sentences"][0]["faithfulness"] != "supported"
                if kind == "fault":
                    if caught_l2:
                        l2_faults_caught += 1
                    else:
                        l2_failures.append(f"L1+L2 missed {cid} ({item.get('fault_type')})")
                else:
                    if caught_l2:
                        l2_false_pos += 1
                        l2_failures.append(f"L1+L2 false positive {cid}")
    finally:
        settings.FAITHFULNESS_JUDGE_ENABLED = old_judge_flag

    l1_only_summary = {
        "mode": "L1 only",
        "faults_total": l1_faults_total,
        "faults_caught": l1_faults_caught,
        "detection_rate_pct": round((l1_faults_caught / l1_faults_total) * 100, 2) if l1_faults_total else 0.0,
        "controls_total": l1_controls_total,
        "false_positives": l1_false_pos,
        "false_positive_rate_pct": round((l1_false_pos / l1_controls_total) * 100, 2) if l1_controls_total else 0.0,
        "failures": l1_failures,
    }

    if live:
        l1_l2_summary: dict[str, Any] = {
            "mode": f"L1 + L2 judge ({', '.join(sorted(l2_tiers_used)) or ', '.join(available_judge_tiers)})",
            "faults_total": l1_faults_total,
            "faults_caught": l2_faults_caught,
            "detection_rate_pct": round((l2_faults_caught / l1_faults_total) * 100, 2) if l1_faults_total else 0.0,
            "controls_total": l1_controls_total,
            "false_positives": l2_false_pos,
            "false_positive_rate_pct": round((l2_false_pos / l1_controls_total) * 100, 2) if l1_controls_total else 0.0,
            "failures": l2_failures,
        }
    else:
        l1_l2_summary = {
            "mode": "not run (offline — L1 only)",
            "status": "skipped_no_live_judge",
            "prerequisites": L2_PREREQUISITES_DOC,
        }

    is_default = dataset_path.resolve() == DEFAULT_DATASET_PATH.resolve()
    return {
        "dataset": str(dataset_path.relative_to(BACKEND_DIR)) if dataset_path.is_relative_to(BACKEND_DIR) else str(dataset_path),
        "dataset_role": "development_set" if is_default else "held_out_or_custom_file",
        "evaluation_mode": "L1 + L2 judge" if live else "L1 only",
        "l1_only": l1_only_summary,
        "l1_plus_l2_judge": l1_l2_summary,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate FaithfulnessService (L1 only vs L1 + L2 judge).")
    parser.add_argument("--file", type=Path, default=DEFAULT_DATASET_PATH, help="Path to explanation fault JSONL dataset.")
    parser.add_argument("--live", action="store_true", help="Run L2 judge using an active tier distinct from --generator-tier.")
    parser.add_argument("--generator-tier", type=str, default="gemini", help="Generator tier excluded when picking distinct L2 judge.")
    parser.add_argument("--output", type=Path, default=None, help="Optional output JSON path.")
    args = parser.parse_args()

    try:
        report = evaluate_explain_faults(
            args.file,
            live=args.live,
            generator_tier=args.generator_tier,
        )
    except RuntimeError as exc:
        print(json.dumps({"error": str(exc)}, indent=2), file=sys.stderr)
        sys.exit(2)

    out_path = args.output
    if out_path is None and args.file.resolve() == DEFAULT_DATASET_PATH.resolve() and not args.live:
        out_path = DEFAULT_REPORT_PATH
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
