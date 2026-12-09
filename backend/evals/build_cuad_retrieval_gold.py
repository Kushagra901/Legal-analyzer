"""
Build CUAD-derived retrieval gold dataset using load_cuad_dataset from
scripts/evaluate_contracts.py and random.seed(42) sampling (Plan Section 7.2 A).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import sys
from pathlib import Path
from typing import Any

import yaml

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from scripts.evaluate_contracts import ALL_41_CUAD_CATEGORIES, load_cuad_dataset  # noqa: E402


def load_category_queries(yaml_path: Path) -> dict[str, str]:
    """Load and validate the 41 natural-language CUAD category query templates."""
    with open(yaml_path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    mapping = data.get("categories") or {}
    missing = [cat for cat in ALL_41_CUAD_CATEGORIES if cat not in mapping]
    if missing:
        raise ValueError(f"Missing CUAD categories in {yaml_path}: {missing}")
    return {cat: str(mapping[cat]).strip() for cat in ALL_41_CUAD_CATEGORIES}


def locate_answer_spans(contract_text: str, snippets: list[str]) -> list[dict[str, Any]]:
    """Locate character offsets [start, end) for each CUAD annotation snippet in contract_text."""
    spans: list[dict[str, Any]] = []
    seen_ranges: set[tuple[int, int]] = set()
    for snippet in snippets:
        clean = (snippet or "").strip()
        if not clean:
            continue
        pos = contract_text.find(clean)
        if pos == -1:
            # Try collapsing internal whitespace once if CUAD normalized whitespace
            normalized = " ".join(clean.split())
            pos = contract_text.find(normalized)
            matched_len = len(normalized)
        else:
            matched_len = len(clean)
        if pos != -1:
            span_key = (pos, pos + matched_len)
            if span_key not in seen_ranges:
                seen_ranges.add(span_key)
                spans.append({"start": pos, "end": pos + matched_len, "text": clean[:160]})
    return spans


def build_cuad_retrieval_gold(
    cuad_path: Path,
    queries_yaml: Path,
    output_jsonl: Path,
    contracts_json: Path,
    num_contracts: int = 30,
    seed: int = 42,
) -> tuple[int, int]:
    """
    Sample num_contracts via random.seed(seed) and write 41 retrieval items per contract
    into output_jsonl plus deduplicated contract texts in contracts_json.
    Returns (contracts_written, items_written).
    """
    category_queries = load_category_queries(queries_yaml)
    dataset = load_cuad_dataset(cuad_path=str(cuad_path), force_mock=False, auto_download=False)
    if not dataset:
        raise RuntimeError(f"No CUAD contracts loaded from {cuad_path}")

    rng = random.Random(seed)
    sample_size = min(num_contracts, len(dataset))
    sampled = rng.sample(dataset, sample_size)

    output_jsonl.parent.mkdir(parents=True, exist_ok=True)
    contracts_json.parent.mkdir(parents=True, exist_ok=True)

    contracts_store: dict[str, dict[str, Any]] = {}
    items_written = 0

    with open(output_jsonl, "w", encoding="utf-8") as out_f:
        for doc_idx, contract in enumerate(sampled):
            title = str(contract.get("title") or f"CUAD-{doc_idx}")
            text = str(contract.get("text") or "")
            doc_id = hashlib.sha256(f"{doc_idx}:{title}".encode()).hexdigest()[:12]
            contracts_store[doc_id] = {"doc_id": doc_id, "title": title, "text": text}

            annotations = contract.get("annotations") or {}
            gt_cats = set(contract.get("ground_truth_categories") or [])

            for cat in ALL_41_CUAD_CATEGORIES:
                snippets = annotations.get(cat, []) if cat in gt_cats else []
                gold_spans = locate_answer_spans(text, snippets) if snippets else []
                answerable = bool(gold_spans)
                item = {
                    "id": f"cuad-{seed}-{doc_id}-{cat.lower().replace(' ', '_').replace('/', '_')}",
                    "doc_id": doc_id,
                    "title": title,
                    "category": cat,
                    "query": category_queries[cat],
                    "answerable": answerable,
                    "gold_spans": [{"start": s["start"], "end": s["end"]} for s in gold_spans],
                }
                out_f.write(json.dumps(item, ensure_ascii=True) + "\n")
                items_written += 1

    with open(contracts_json, "w", encoding="utf-8") as cf:
        json.dump(contracts_store, cf, ensure_ascii=True)

    return len(sampled), items_written


def main() -> None:
    """CLI entrypoint for building CUAD retrieval gold sets."""
    parser = argparse.ArgumentParser(description="Build CUAD-derived retrieval gold dataset.")
    parser.add_argument("--cuad-path", default=os.path.join("data", "CUAD_v1.json"))
    parser.add_argument("--queries-yaml", default=os.path.join("evals", "category_queries.yaml"))
    parser.add_argument("--output-jsonl", default=os.path.join("evals", "datasets", "cuad_retrieval_gold.jsonl"))
    parser.add_argument("--contracts-json", default=os.path.join("evals", "datasets", "cuad_contracts_30.json"))
    parser.add_argument("--contracts", type=int, default=30)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    n_docs, n_items = build_cuad_retrieval_gold(
        cuad_path=Path(args.cuad_path),
        queries_yaml=Path(args.queries_yaml),
        output_jsonl=Path(args.output_jsonl),
        contracts_json=Path(args.contracts_json),
        num_contracts=args.contracts,
        seed=args.seed,
    )
    print(f"Built {n_items} retrieval items across {n_docs} CUAD contracts (seed={args.seed}).")


if __name__ == "__main__":
    main()
