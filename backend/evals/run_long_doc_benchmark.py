"""
Phase 2 trimmed long-document benchmark (Plan Section 7.5).
Concatenates CUAD contracts to roughly 50 pages (~150,000 chars) and 100 pages (~300,000 chars),
evaluating S1 whole-document context feasibility, S2 dense retrieval, and S3 hybrid (+rerank) retrieval.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.embedding_service import EmbeddingService  # noqa: E402
from app.services.llm_telemetry import estimate_call_cost_usd  # noqa: E402
from evals.metrics import aggregate_retrieval_results  # noqa: E402
from evals.run_retrieval_eval import (  # noqa: E402
    DEFAULT_CACHE_PATH,
    DiskEmbeddingCache,
    _evaluate_query_in_memory,
    build_chunks_for_text,
    load_cuad_gold_and_contracts,
)

CHARS_PER_PAGE = 3000
MAX_WHOLE_DOC_CHARS_GEMINI = 900_000  # conservative 225k-token char cap for Gemini Flash
MAX_WHOLE_DOC_CHARS_OLLAMA = 16_000   # num_ctx=4096 in _execute_ollama_request


def build_concatenated_long_doc(
    target_pages: int,
    gold_items: list[dict[str, Any]],
    contracts: dict[str, dict[str, Any]],
    max_queries: int = 25,
) -> tuple[str, list[dict[str, Any]]]:
    """
    Concatenate CUAD contracts until reaching ~target_pages * 3000 chars and shift gold spans cleanly.
    Returns (combined_text, shifted_answerable_items).
    """
    target_chars = target_pages * CHARS_PER_PAGE
    parts: list[str] = []
    doc_offsets: dict[str, int] = {}
    current_len = 0

    for doc_id, contract in contracts.items():
        header = f"\n\n=== CONTRACT: {contract['title']} ===\n\n"
        start_offset = current_len + len(header)
        doc_offsets[doc_id] = start_offset
        segment = header + contract["text"]
        parts.append(segment)
        current_len += len(segment)
        if current_len >= target_chars:
            break

    combined_text = "".join(parts)
    shifted_items: list[dict[str, Any]] = []
    for item in gold_items:
        doc_id = str(item["doc_id"])
        if doc_id not in doc_offsets or not item.get("answerable"):
            continue
        shift = doc_offsets[doc_id]
        shifted_spans = [
            {"start": int(g["start"]) + shift, "end": int(g["end"]) + shift}
            for g in item.get("gold_spans", [])
        ]
        if shifted_spans:
            shifted_items.append(
                {
                    "id": item["id"],
                    "doc_id": f"long_{target_pages}p",
                    "query": item["query"],
                    "answerable": True,
                    "gold_spans": shifted_spans,
                }
            )
            if len(shifted_items) >= max_queries:
                break

    return combined_text, shifted_items


def run_benchmark(
    gold_path: Path,
    contracts_json: Path,
    cache_path: Path,
    output_json: Path,
    offline: bool = False,
) -> dict[str, Any]:
    """Evaluate S1 whole-doc feasibility, S2 dense, and S3 hybrid/rerank at 50p and 100p."""
    gold_items, contracts = load_cuad_gold_and_contracts(gold_path, contracts_json, max_contracts=30)
    cache = DiskEmbeddingCache(cache_path)
    embed_svc = EmbeddingService(batch_size=50, batch_delay=0.25)

    results_by_scale: dict[str, Any] = {}
    for pages in (50, 100):
        long_text, queries = build_concatenated_long_doc(pages, gold_items, contracts)
        chunks = build_chunks_for_text(long_text, variant="A", embed_svc=embed_svc)
        chunk_vecs = cache.get_many(
            [c["indexed_text"] for c in chunks],
            embed_svc=embed_svc,
            offline=offline,
            allow_hash_fallback=offline,
        )
        q_vecs = cache.get_many(
            [q["query"] for q in queries],
            embed_svc=embed_svc,
            offline=offline,
            allow_hash_fallback=offline,
        )
        all_spans = [(c["start_char"], c["end_char"]) for c in chunks]

        approx_whole_tokens = max(1, len(long_text) // 4)
        s1_fits_gemini = len(long_text) <= MAX_WHOLE_DOC_CHARS_GEMINI
        s1_fits_ollama = len(long_text) <= MAX_WHOLE_DOC_CHARS_OLLAMA
        s1_summary = {
            "strategy": "S1_whole_doc_prompt",
            "fits_gemini_window": s1_fits_gemini,
            "fits_ollama_num_ctx_4096": s1_fits_ollama,
            "est_input_tokens_per_query": approx_whole_tokens,
            "est_cost_usd_per_query_gemini": estimate_call_cost_usd(
                "gemini", "gemini-3.1-flash-lite", input_tokens=approx_whole_tokens, output_tokens=200
            ),
            "recall_at_5_proxy": 1.0 if s1_fits_gemini else 0.0,
        }

        scale_strategies: dict[str, Any] = {"S1": s1_summary}
        for label, mode in (("S2", "dense"), ("S3", "hybrid_rerank")):
            per_query: list[dict[str, Any]] = []
            prompt_tokens_list: list[int] = []
            t_start = time.perf_counter()
            rerank_active = False

            for q_item, q_vec in zip(queries, q_vecs, strict=True):
                ranked, lat_ms, r_ok = _evaluate_query_in_memory(
                    query=q_item["query"],
                    query_vec=q_vec,
                    chunks=chunks,
                    chunk_vecs=chunk_vecs,
                    mode=mode,
                    top_k=5,
                )
                if r_ok:
                    rerank_active = True
                retrieved_chars = sum(
                    len(chunks[r["chunk_index"]]["indexed_text"])
                    for r in ranked
                    if r["chunk_index"] < len(chunks)
                )
                prompt_tokens_list.append(max(1, (retrieved_chars + len(q_item["query"])) // 4))
                per_query.append(
                    {
                        "id": q_item["id"],
                        "answerable": True,
                        "gold_spans": [(g["start"], g["end"]) for g in q_item["gold_spans"]],
                        "retrieved_spans": [(r["start_char"], r["end_char"]) for r in ranked],
                        "all_candidate_spans": all_spans,
                        "top_score": ranked[0]["score"] if ranked else 0.0,
                        "latency_ms": lat_ms,
                    }
                )

            agg = aggregate_retrieval_results(per_query)
            avg_in_tokens = round(sum(prompt_tokens_list) / max(1, len(prompt_tokens_list)))
            scale_strategies[label] = {
                "strategy": f"{label}_{mode}",
                "rerank_active": rerank_active,
                "recall_at_5": agg["recall_at_5"],
                "mrr": agg["mrr"],
                "ndcg_at_10": agg["ndcg_at_10"],
                "p50_ms": agg["latency_ms"]["p50"],
                "p95_ms": agg["latency_ms"]["p95"],
                "total_wall_ms": round((time.perf_counter() - t_start) * 1000.0, 2),
                "avg_context_tokens_per_query": avg_in_tokens,
                "est_cost_usd_per_query_gemini": estimate_call_cost_usd(
                    "gemini", "gemini-3.1-flash-lite", input_tokens=avg_in_tokens, output_tokens=200
                ),
            }

        results_by_scale[f"{pages}_pages"] = {
            "target_pages": pages,
            "actual_chars": len(long_text),
            "approx_pages": round(len(long_text) / CHARS_PER_PAGE, 1),
            "chunks_count": len(chunks),
            "queries_count": len(queries),
            "strategies": scale_strategies,
        }

    cache.save()
    output_json.parent.mkdir(parents=True, exist_ok=True)
    with open(output_json, "w", encoding="utf-8") as f:
        json.dump(results_by_scale, f, indent=2)
    return results_by_scale


def main() -> None:
    """CLI entrypoint for long-document retrieval benchmark."""
    parser = argparse.ArgumentParser(description="Run 50p and 100p long-document retrieval benchmark.")
    parser.add_argument("--gold", default=str(BACKEND_DIR / "evals" / "datasets" / "cuad_retrieval_gold.jsonl"))
    parser.add_argument("--contracts-json", default=str(BACKEND_DIR / "evals" / "datasets" / "cuad_contracts_30.json"))
    parser.add_argument("--cache-file", default=str(DEFAULT_CACHE_PATH))
    parser.add_argument("--offline", action="store_true")
    parser.add_argument(
        "--output-json",
        default=str(BACKEND_DIR / "evals" / "reports" / "long_doc_benchmark.json"),
    )
    args = parser.parse_args()

    payload = run_benchmark(
        gold_path=Path(args.gold),
        contracts_json=Path(args.contracts_json),
        cache_path=Path(args.cache_file),
        output_json=Path(args.output_json),
        offline=args.offline,
    )
    print(json.dumps(payload, indent=2))


if __name__ == "__main__":
    main()
