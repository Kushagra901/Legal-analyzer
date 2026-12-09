"""
Citation verification fault-set evaluation runner (Phase 3 Task 3.7).

Supports:
  --file <path>  Evaluate any JSONL citation-fault dataset (defaults to the
                 26-item development set in evals/datasets/citation_faults.jsonl).
                 Never modifies or tunes on custom held-out files.
  --live         Enable L2 entailment judge via a distinct LLM tier (e.g., local
                 Ollama via OLLAMA_BASE_URL, ANTHROPIC_API_KEY, or GEMINI_API_KEY).
                 Offline runs mark results explicitly as 'L1 only'.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.citation_verifier_service import CitationVerifierService, verify_single_claim_citation
from app.services.faithfulness_service import FaithfulnessService
from app.services.llm_service import LLMService

DEFAULT_DATASET_PATH = BACKEND_DIR / "evals" / "datasets" / "citation_faults.jsonl"
DEFAULT_REPORT_PATH = BACKEND_DIR / "evals" / "reports" / "citation_eval.json"

L2_PREREQUISITES_DOC = (
    "Live L2 citation judge requires an active LLM tier in environment variables: "
    "local Ollama (OLLAMA_BASE_URL + OLLAMA_MODEL), ANTHROPIC_API_KEY, or GEMINI_API_KEY."
)


def evaluate_citation_dataset(
    dataset_path: Path,
    live: bool = False,
    llm_service: LLMService | None = None,
) -> dict[str, Any]:
    """Run deterministic L1 (+ optional live L2 judge) citation evaluation on JSONL cases."""
    llm = llm_service or LLMService()
    available_tiers = FaithfulnessService(llm_service=llm)._available_tiers_excluding("")
    if live and not available_tiers:
        raise RuntimeError(
            "Cannot run --live citation evaluation: no active LLM tier detected. "
            + L2_PREREQUISITES_DOC
        )

    verifier = CitationVerifierService(llm_service=llm)
    faults_total = 0
    faults_caught = 0
    controls_total = 0
    controls_false_pos = 0
    by_type: dict[str, dict[str, int]] = defaultdict(lambda: {"total": 0, "caught": 0})
    failures: list[str] = []

    for raw_line in dataset_path.read_text(encoding="utf-8").splitlines():
        if not raw_line.strip():
            continue
        item = json.loads(raw_line)
        case_id = str(item.get("id") or "unknown")
        kind = str(item.get("kind") or "fault").lower().strip()
        fault_type = str(item.get("fault_type") or "unknown")
        claim = str(item.get("claim") or item.get("sentence") or "")
        cited_chunk = str(item.get("cited_chunk") or item.get("chunk_text") or item.get("source_quote") or "")
        snippet = item.get("snippet")

        out = verify_single_claim_citation(
            claim=claim,
            cited_chunk=cited_chunk,
            snippet=snippet,
            verifier=verifier,
            use_l2_judge=live,
        )
        verdict = (
            out["stored_citations"][0]["verdict"]
            if out.get("stored_citations")
            else "unsupported"
        )
        caught_as_fault = out["abstained"] or verdict == "unsupported"

        if kind == "fault":
            faults_total += 1
            by_type[fault_type]["total"] += 1
            if caught_as_fault:
                faults_caught += 1
                by_type[fault_type]["caught"] += 1
            else:
                failures.append(f"Missed fault {case_id} ({fault_type}): verdict={verdict}")
        else:
            controls_total += 1
            if caught_as_fault:
                controls_false_pos += 1
                failures.append(f"False positive {case_id}: verdict={verdict}")

    eval_mode = f"L1 + L2 judge ({', '.join(available_tiers)})" if live else "L1 only"
    is_default = dataset_path.resolve() == DEFAULT_DATASET_PATH.resolve()

    return {
        "dataset": str(dataset_path.relative_to(BACKEND_DIR)) if dataset_path.is_relative_to(BACKEND_DIR) else str(dataset_path),
        "dataset_role": "development_set" if is_default else "held_out_or_custom_file",
        "evaluation_mode": eval_mode,
        "l1_only": not live,
        "judge_tiers_available": available_tiers,
        "prerequisites_for_live": L2_PREREQUISITES_DOC,
        "total_cases": faults_total + controls_total,
        "faults_total": faults_total,
        "faults_caught": faults_caught,
        "detection_rate_pct": round((faults_caught / faults_total) * 100, 2) if faults_total else 0.0,
        "controls_total": controls_total,
        "false_positives": controls_false_pos,
        "false_positive_rate_pct": round((controls_false_pos / controls_total) * 100, 2) if controls_total else 0.0,
        "by_fault_type": dict(sorted(by_type.items())),
        "failures": failures,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate Chat Citation Verifier on a citation fault JSONL file.")
    parser.add_argument("--file", type=Path, default=DEFAULT_DATASET_PATH, help="Path to JSONL citation-fault file.")
    parser.add_argument("--live", action="store_true", help="Enable L2 entailment judge via active LLM tier.")
    parser.add_argument("--output", type=Path, default=None, help="Optional output JSON report path.")
    args = parser.parse_args()

    try:
        report = evaluate_citation_dataset(args.file, live=args.live)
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
