"""
Phase 2 retrieval evaluation harness (Plan Section 7.2 D, 7.4, 7.7).
Evaluates dense, bm25, hybrid, and hybrid_rerank across chunking variants A, B, and C
with persistent disk embedding caching and optional CI threshold enforcement.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
import time
from pathlib import Path
from typing import Any

import yaml

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import settings  # noqa: E402
from app.models.database_models import DocumentChunk  # noqa: E402
from app.services.embedding_service import EmbeddingService  # noqa: E402
from app.services.legal_chunker import (  # noqa: E402
    MAJOR_SECTION_REGEX,
    SECONDARY_MARKER_REGEX,
    split_legal_clauses,
)
from app.services.retrieval_service import (  # noqa: E402
    RetrievedChunk,
    apply_cross_encoder_rerank,
    compute_chunk_offsets_from_text,
    rank_bm25_texts,
    reciprocal_rank_fusion,
)
from evals.metrics import aggregate_retrieval_results, paired_retrieval_bootstrap  # noqa: E402

EMBED_MODEL_NAME = "models/gemini-embedding-001"
DEFAULT_CACHE_PATH = BACKEND_DIR / "evals" / "fixtures" / "embeddings" / "gemini_cache.json"


def embedding_cache_key(text_value: str, model_name: str = EMBED_MODEL_NAME) -> str:
    """Deterministic SHA-256 cache key matching Plan Section 7.2 D."""
    return hashlib.sha256(f"{text_value}|{model_name}".encode()).hexdigest()


def _detect_preceding_heading(full_text: str, start_char: int) -> str:
    """Find the closest section heading line at or preceding start_char."""
    if start_char <= 0:
        return ""
    prefix = full_text[:start_char]
    best_line = ""
    best_pos = -1
    for regex in (MAJOR_SECTION_REGEX, SECONDARY_MARKER_REGEX):
        for match in regex.finditer(prefix):
            if match.start() > best_pos:
                line_end = full_text.find("\n", match.start())
                if line_end == -1:
                    line_end = min(len(full_text), match.start() + 120)
                candidate = full_text[match.start() : line_end].strip()
                candidate = re.sub(r"\s+", " ", candidate)[:120]
                if candidate:
                    best_pos = match.start()
                    best_line = candidate
    return best_line


def build_chunks_for_text(
    full_text: str,
    variant: str,
    embed_svc: EmbeddingService | None = None,
) -> list[dict[str, Any]]:
    """
    Build document chunks for comparison variants A, B, or C (Section 7.4):
        A: existing section-aware pipeline chunks (legal_chunker.split_legal_clauses)
        B: naive fixed-window control chunks (800 chars, 150 overlap)
        C: A with nearest section heading prepended to indexed text (same source offsets)
    """
    if not full_text or not full_text.strip():
        return []

    svc = embed_svc or EmbeddingService(api_key="")
    norm_variant = variant.strip().upper()
    if norm_variant not in {"A", "B", "C"}:
        raise ValueError(f"Unsupported chunking variant '{variant}'. Expected A, B, or C.")

    if norm_variant == "B":
        raw_texts = [c["chunk_text"] for c in svc.chunk_text(full_text, chunk_size=800, overlap=150)]
    else:
        raw_texts = split_legal_clauses(full_text)

    offsets = compute_chunk_offsets_from_text(raw_texts, full_text)
    chunks: list[dict[str, Any]] = []
    for idx, (c_text, (s_char, e_char)) in enumerate(zip(raw_texts, offsets, strict=True)):
        indexed_text = c_text
        if norm_variant == "C" and s_char is not None:
            heading = _detect_preceding_heading(full_text, s_char)
            if heading and not c_text.lstrip().startswith(heading[:24]):
                indexed_text = f"[{heading}]\n{c_text}"
        chunks.append(
            {
                "chunk_index": idx,
                "chunk_text": c_text,
                "indexed_text": indexed_text,
                "start_char": s_char,
                "end_char": e_char,
            }
        )
    return chunks


class DiskEmbeddingCache:
    """Persistent SHA-256 embedding cache backed by JSON on disk."""

    def __init__(self, cache_path: Path, model_name: str = EMBED_MODEL_NAME) -> None:
        self.cache_path = cache_path
        self.model_name = model_name
        self.vectors: dict[str, list[float]] = {}
        self.dirty = False
        if cache_path.exists():
            with open(cache_path, encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                self.vectors = {str(k): v for k, v in loaded.items() if isinstance(v, list)}

    def save(self) -> None:
        """Persist modified cache entries atomically when dirty."""
        if not self.dirty:
            return
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.cache_path.with_suffix(".tmp")
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(self.vectors, f)
        tmp_path.replace(self.cache_path)
        self.dirty = False

    def get_many(
        self,
        texts: list[str],
        embed_svc: EmbeddingService,
        offline: bool = False,
        allow_hash_fallback: bool = False,
    ) -> list[list[float]]:
        """Return 768-dim vectors for all texts using cache first, then live batch API."""
        keys = [embedding_cache_key(t, self.model_name) for t in texts]
        missing_pairs: list[tuple[str, str]] = []
        seen_missing: set[str] = set()
        for key, txt in zip(keys, texts, strict=True):
            if key not in self.vectors and key not in seen_missing:
                missing_pairs.append((key, txt))
                seen_missing.add(key)

        if missing_pairs:
            if offline or not (embed_svc.api_key or settings.GEMINI_API_KEY):
                if not allow_hash_fallback:
                    reason = (
                        f"Offline eval cache miss for {len(missing_pairs)} text(s) in {self.cache_path}."
                        if offline
                        else "GEMINI_API_KEY not configured for uncached embeddings (pass --offline)."
                    )
                    raise RuntimeError(reason)
                for key, txt in missing_pairs:
                    self.vectors[key] = embed_svc._generate_fallback_embedding(txt)
                    self.dirty = True
                return [self.vectors[k] for k in keys]

            batch_sz = max(1, min(20, embed_svc.batch_size))
            delay_s = max(0.5, float(embed_svc.batch_delay))
            for idx in range(0, len(missing_pairs), batch_sz):
                batch_slice = missing_pairs[idx : idx + batch_sz]
                batch_texts = [t for _, t in batch_slice]
                if idx > 0 and delay_s > 0:
                    time.sleep(delay_s)

                computed: list[list[float]] | None = None
                for cooldown_try in range(3):
                    try:
                        computed = embed_svc._call_gemini_batch_api(batch_texts)
                        break
                    except Exception as exc:
                        status_code = getattr(getattr(exc, "response", None), "status_code", None)
                        if status_code == 429 and cooldown_try < 2:
                            wait_secs = 65.0
                            print(
                                f"Gemini 429 rate-limit at batch {idx // batch_sz + 1}; cooling down {wait_secs:.0f}s...",
                                file=sys.stderr,
                            )
                            time.sleep(wait_secs)
                            continue
                        self.save()
                        raise RuntimeError(
                            f"Live Gemini embedding failed ({type(exc).__name__}: {exc}); "
                            "cached progress saved without writing hash fallback vectors."
                        ) from exc

                if not computed or len(computed) != len(batch_slice) or any(
                    len(v) != embed_svc.embedding_dim for v in computed
                ):
                    self.save()
                    raise RuntimeError("Gemini embedding API returned malformed or incomplete vector batch.")

                for (key, _), vec in zip(batch_slice, computed, strict=True):
                    self.vectors[key] = [round(float(x), 6) for x in vec]
                self.dirty = True
                self.save()

        return [self.vectors[k] for k in keys]


def _cosine_normalized(vec_a: list[float], vec_b: list[float]) -> float:
    """Compute [0, 1] normalized cosine similarity matching EmbeddingService.search_similar_chunks."""
    dot = sum(a * b for a, b in zip(vec_a, vec_b, strict=False))
    norm_a = math.sqrt(sum(a * a for a in vec_a)) or 1.0
    norm_b = math.sqrt(sum(b * b for b in vec_b)) or 1.0
    cos = dot / (norm_a * norm_b)
    return max(0.0, min(1.0, (cos + 1.0) / 2.0))


def _evaluate_query_with_signals(
    query: str,
    query_vec: list[float],
    chunks: list[dict[str, Any]],
    chunk_vecs: list[list[float]],
    mode: str,
    top_k: int,
) -> tuple[list[dict[str, Any]], float, bool, float]:
    """Run one retrieval mode and return (ranked, latency_ms, rerank_ok, dense_top_score)."""
    t0 = time.perf_counter()
    rerank_active = False

    dense_scored = [
        (idx, _cosine_normalized(query_vec, c_vec))
        for idx, c_vec in enumerate(chunk_vecs)
    ]
    dense_scored.sort(key=lambda pair: (-pair[1], pair[0]))
    dense_top_score = float(dense_scored[0][1]) if dense_scored else 0.0

    if mode == "dense":
        selected = [
            {
                "chunk_index": chunks[idx]["chunk_index"],
                "start_char": chunks[idx]["start_char"],
                "end_char": chunks[idx]["end_char"],
                "score": score,
            }
            for idx, score in dense_scored[:top_k]
        ]
        return selected, (time.perf_counter() - t0) * 1000.0, False, dense_top_score

    bm25_raw = rank_bm25_texts(query, [c["indexed_text"] for c in chunks])
    bm25_positive = [(idx, s) for idx, s in bm25_raw if s > 0.0]

    if mode == "bm25":
        selected = [
            {
                "chunk_index": chunks[idx]["chunk_index"],
                "start_char": chunks[idx]["start_char"],
                "end_char": chunks[idx]["end_char"],
                "score": score,
            }
            for idx, score in bm25_positive[:top_k]
        ]
        return selected, (time.perf_counter() - t0) * 1000.0, False, dense_top_score

    # hybrid & hybrid_rerank: RRF over top-20 dense + top-20 positive BM25
    dense_top = [str(idx) for idx, _ in dense_scored[:20]]
    dense_rank_map = {str(idx): r for r, (idx, _) in enumerate(dense_scored[:20], start=1)}
    bm25_top = [str(idx) for idx, _ in bm25_positive[:20]]
    fused = reciprocal_rank_fusion([dense_top, bm25_top], dense_ranks=dense_rank_map, rrf_k=60)

    if mode == "hybrid":
        selected = [
            {
                "chunk_index": chunks[int(idx_s)]["chunk_index"],
                "start_char": chunks[int(idx_s)]["start_char"],
                "end_char": chunks[int(idx_s)]["end_char"],
                "score": rrf_score,
            }
            for idx_s, rrf_score in fused[:top_k]
        ]
        return selected, (time.perf_counter() - t0) * 1000.0, False, dense_top_score

    # hybrid_rerank: attempt local cross-encoder over top-20 hybrid candidates (fail-open)
    candidates = []
    for idx_s, rrf_score in fused[:20]:
        c = chunks[int(idx_s)]
        dummy_orm = DocumentChunk(chunk_index=c["chunk_index"], chunk_text=c["indexed_text"])
        candidates.append(
            RetrievedChunk(
                chunk=dummy_orm,
                chunk_id=idx_s,
                chunk_index=c["chunk_index"],
                chunk_text=c["indexed_text"],
                score=rrf_score,
                mode_used="hybrid",
                start_char=c["start_char"],
                end_char=c["end_char"],
                rrf_score=rrf_score,
            )
        )
    reranked, rerank_active = apply_cross_encoder_rerank(query=query, candidates=candidates, k=top_k)
    selected = [
        {
            "chunk_index": rc.chunk_index,
            "start_char": rc.start_char,
            "end_char": rc.end_char,
            "score": rc.score,
        }
        for rc in reranked
    ]
    return selected, (time.perf_counter() - t0) * 1000.0, rerank_active, dense_top_score


def _evaluate_query_in_memory(
    query: str,
    query_vec: list[float],
    chunks: list[dict[str, Any]],
    chunk_vecs: list[list[float]],
    mode: str,
    top_k: int,
) -> tuple[list[dict[str, Any]], float, bool]:
    """Run one retrieval mode over in-memory document chunks and return (ranked, latency_ms, rerank_ok)."""
    selected, lat_ms, rerank_ok, _dense_top = _evaluate_query_with_signals(
        query=query,
        query_vec=query_vec,
        chunks=chunks,
        chunk_vecs=chunk_vecs,
        mode=mode,
        top_k=top_k,
    )
    return selected, lat_ms, rerank_ok


def evaluate_dataset(
    items: list[dict[str, Any]],
    contracts_by_id: dict[str, dict[str, Any]],
    modes: list[str],
    chunking_variants: list[str],
    cache: DiskEmbeddingCache,
    embed_svc: EmbeddingService,
    top_k: int = 10,
    offline: bool = False,
    allow_hash_fallback: bool = False,
) -> dict[str, Any]:
    """Run retrieval evaluation across requested chunking variants and modes."""
    unique_queries = sorted({str(it["query"]) for it in items})
    query_vecs = cache.get_many(
        unique_queries,
        embed_svc=embed_svc,
        offline=offline,
        allow_hash_fallback=allow_hash_fallback,
    )
    query_vec_map = dict(zip(unique_queries, query_vecs, strict=True))

    items_by_doc: dict[str, list[dict[str, Any]]] = {}
    for item in items:
        items_by_doc.setdefault(str(item["doc_id"]), []).append(item)

    matrix: dict[str, dict[str, Any]] = {}
    records_by_key: dict[str, list[dict[str, Any]]] = {}
    for variant in chunking_variants:
        doc_chunks: dict[str, list[dict[str, Any]]] = {}
        doc_chunk_vecs: dict[str, list[list[float]]] = {}
        for doc_id in items_by_doc:
            contract = contracts_by_id[doc_id]
            chunks = build_chunks_for_text(contract["text"], variant=variant, embed_svc=embed_svc)
            doc_chunks[doc_id] = chunks
            if chunks:
                c_vecs = cache.get_many(
                    [c["indexed_text"] for c in chunks],
                    embed_svc=embed_svc,
                    offline=offline,
                    allow_hash_fallback=allow_hash_fallback,
                )
            else:
                c_vecs = []
            doc_chunk_vecs[doc_id] = c_vecs

        for mode in modes:
            key = f"{variant}:{mode}"
            per_query_records: list[dict[str, Any]] = []
            rerank_ever_active = False

            for doc_id, doc_items in items_by_doc.items():
                chunks = doc_chunks[doc_id]
                c_vecs = doc_chunk_vecs[doc_id]
                all_spans = [(c["start_char"], c["end_char"]) for c in chunks]
                for item in doc_items:
                    q_text = str(item["query"])
                    ranked, lat_ms, rerank_ok, dense_top_score = _evaluate_query_with_signals(
                        query=q_text,
                        query_vec=query_vec_map[q_text],
                        chunks=chunks,
                        chunk_vecs=c_vecs,
                        mode=mode,
                        top_k=top_k,
                    )
                    if rerank_ok:
                        rerank_ever_active = True
                    per_query_records.append(
                        {
                            "id": item["id"],
                            "answerable": bool(item["answerable"]),
                            "gold_spans": [(g["start"], g["end"]) for g in item.get("gold_spans", [])],
                            "retrieved_spans": [(r["start_char"], r["end_char"]) for r in ranked],
                            "all_candidate_spans": all_spans,
                            "top_score": ranked[0]["score"] if ranked else 0.0,
                            "dense_top_score": dense_top_score,
                            "latency_ms": lat_ms,
                        }
                    )

            records_by_key[key] = per_query_records
            agg = aggregate_retrieval_results(per_query_records)
            agg["chunking"] = variant
            agg["mode"] = mode
            agg["rerank_active"] = rerank_ever_active
            matrix[key] = agg

    paired_comparisons: dict[str, dict[str, Any]] = {}
    for variant in chunking_variants:
        dense_key = f"{variant}:dense"
        hybrid_key = f"{variant}:hybrid"
        if dense_key in records_by_key and hybrid_key in records_by_key:
            boot = paired_retrieval_bootstrap(records_by_key[dense_key], records_by_key[hybrid_key])
            dense_p95 = float(matrix[dense_key]["latency_ms"]["p95"])
            hybrid_p95 = float(matrix[hybrid_key]["latency_ms"]["p95"])
            added_p95 = round(hybrid_p95 - dense_p95, 4)
            recall_ci = boot["recall_at_5"]
            recall_gain_excludes_zero = bool(recall_ci["ci_low"] > 0.0)
            within_50ms_gate = bool(added_p95 <= 50.0)
            paired_comparisons[f"{variant}:hybrid_vs_dense"] = {
                "chunking": variant,
                "contracts_count": len(items_by_doc),
                **boot,
                "dense_p95_ms": round(dense_p95, 4),
                "hybrid_p95_ms": round(hybrid_p95, 4),
                "added_p95_ms": added_p95,
                "latency_within_50ms_gate": within_50ms_gate,
                "recall_at_5_gain_ci_excludes_zero": recall_gain_excludes_zero,
                "abstention_auroc_mode": matrix[hybrid_key]["abstention"]["auroc"],
                "abstention_auroc_dense_signal": matrix[hybrid_key]["abstention_dense_signal"]["auroc"],
                "switch_eligible": bool(recall_gain_excludes_zero and within_50ms_gate),
            }

    return {
        "contracts_count": len(items_by_doc),
        "queries_count": len(items),
        "matrix": matrix,
        "paired_comparisons": paired_comparisons,
    }


def load_cuad_gold_and_contracts(
    gold_path: Path,
    contracts_json_path: Path,
    max_contracts: int | None = None,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Load gold JSONL and corresponding contract texts, optionally capped to max_contracts."""
    with open(contracts_json_path, encoding="utf-8") as cf:
        contracts = json.load(cf)
    items: list[dict[str, Any]] = []
    allowed_docs: list[str] = []
    seen_docs: set[str] = set()
    with open(gold_path, encoding="utf-8") as gf:
        for line in gf:
            s = line.strip()
            if not s:
                continue
            row = json.loads(s)
            doc_id = str(row["doc_id"])
            if doc_id not in seen_docs:
                if max_contracts is not None and len(allowed_docs) >= max_contracts:
                    continue
                seen_docs.add(doc_id)
                allowed_docs.append(doc_id)
            if doc_id in seen_docs:
                items.append(row)
    return items, {did: contracts[did] for did in allowed_docs}


def format_markdown_table(cuad_report: dict[str, Any], manual_report: dict[str, Any] | None = None) -> str:
    """Render evaluation metrics cleanly as a Markdown comparison table."""
    lines = [
        "# Retrieval Evaluation Report",
        "",
        f"Contracts evaluated: **{cuad_report['contracts_count']}** | Queries: **{cuad_report['queries_count']}**",
        "",
        "## CUAD-Derived Retrieval Matrix",
        "",
        "| Chunking | Mode | Recall@3 | Recall@5 | Recall@8 | MRR | nDCG@10 | Mode AUROC | Dense Signal AUROC | p50 ms | p95 ms |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for _key, row in cuad_report["matrix"].items():
        auroc = row["abstention"]["auroc"]
        dense_auroc = row.get("abstention_dense_signal", {}).get("auroc")
        auroc_str = f"{auroc:.4f}" if auroc is not None else "n/a"
        dense_auroc_str = f"{dense_auroc:.4f}" if dense_auroc is not None else "n/a"
        lines.append(
            f"| {row['chunking']} | {row['mode']} | {row['recall_at_3']:.4f} | "
            f"{row['recall_at_5']:.4f} | {row['recall_at_8']:.4f} | {row['mrr']:.4f} | "
            f"{row['ndcg_at_10']:.4f} | {auroc_str} | {dense_auroc_str} | "
            f"{row['latency_ms']['p50']:.2f} | {row['latency_ms']['p95']:.2f} |"
        )
    paired = cuad_report.get("paired_comparisons") or {}
    if paired:
        lines.extend(
            [
                "",
                "## Paired Bootstrap 95% CIs & Default Switch Check (Hybrid vs Dense)",
                "",
                "| Chunking | n (answerable / contracts) | Recall@5 Delta [95% CI] | MRR Delta [95% CI] | nDCG@10 Delta [95% CI] | Added p95 ms (<= 50 ms) | Switch Eligible |",
                "|---|---:|---|---|---|---:|---|",
            ]
        )
        for _comp_key, comp in paired.items():
            r5 = comp["recall_at_5"]
            mrr = comp["mrr"]
            ndcg = comp["ndcg_at_10"]
            lines.append(
                f"| {comp['chunking']} | {comp['n_answerable']} / {comp['contracts_count']} | "
                f"{r5['mean_diff']:+.4f} [{r5['ci_low']:+.4f}, {r5['ci_high']:+.4f}] | "
                f"{mrr['mean_diff']:+.4f} [{mrr['ci_low']:+.4f}, {mrr['ci_high']:+.4f}] | "
                f"{ndcg['mean_diff']:+.4f} [{ndcg['ci_low']:+.4f}, {ndcg['ci_high']:+.4f}] | "
                f"{comp['added_p95_ms']:+.2f} ({'pass' if comp['latency_within_50ms_gate'] else 'fail'}) | "
                f"{'yes' if comp['switch_eligible'] else 'no'} |"
            )
    if manual_report is not None and manual_report.get("queries_count", 0) > 0:
        lines.extend(
            [
                "",
                "## Manual QA Retrieval Matrix",
                "",
                "| Chunking | Mode | Recall@5 | MRR | nDCG@10 | Abstention AUROC | p95 ms |",
                "|---|---|---:|---:|---:|---:|---:|",
            ]
        )
        for _key, row in manual_report["matrix"].items():
            auroc = row["abstention"]["auroc"]
            auroc_str = f"{auroc:.4f}" if auroc is not None else "n/a"
            lines.append(
                f"| {row['chunking']} | {row['mode']} | {row['recall_at_5']:.4f} | "
                f"{row['mrr']:.4f} | {row['ndcg_at_10']:.4f} | {auroc_str} | {row['latency_ms']['p95']:.2f} |"
            )
    else:
        lines.extend(["", "_Manual QA set (`qa_manual.jsonl`) is currently empty (awaiting owner labels)._"])
    return "\n".join(lines) + "\n"


def check_thresholds(report: dict[str, Any], thresholds_path: Path) -> list[str]:
    """Validate report matrix against evals/thresholds.yaml; return list of failure strings."""
    with open(thresholds_path, encoding="utf-8") as f:
        cfg = yaml.safe_load(f) or {}

    failures: list[str] = []
    tolerance = float(cfg.get("tolerance", 0.0))
    checks = cfg.get("checks") or {}
    matrix = report.get("matrix") or {}

    for combo_key, rules in checks.items():
        if combo_key not in matrix:
            failures.append(f"Missing evaluation combination '{combo_key}' required by thresholds.yaml")
            continue
        metrics = matrix[combo_key]
        for metric_name in ("recall_at_5", "mrr", "ndcg_at_10"):
            min_key = f"min_{metric_name}"
            if min_key in rules:
                required = float(rules[min_key]) - tolerance
                actual = float(metrics[metric_name])
                if actual < required:
                    failures.append(
                        f"{combo_key} {metric_name}={actual:.4f} dropped below floor {required:.4f} (base {rules[min_key]} - tol {tolerance})"
                    )
        if "max_p95_ms" in rules:
            actual_p95 = float(metrics["latency_ms"]["p95"])
            if actual_p95 > float(rules["max_p95_ms"]):
                failures.append(
                    f"{combo_key} p95 latency={actual_p95:.2f}ms exceeded limit {rules['max_p95_ms']}ms"
                )
    return failures


def _load_manual_gold(manual_path: Path) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Load non-empty manual QA items and extract their test-documents text."""
    if not manual_path.exists():
        return [], {}
    rows: list[dict[str, Any]] = []
    with open(manual_path, encoding="utf-8") as f:
        for line in f:
            s = line.strip()
            if s:
                rows.append(json.loads(s))
    if not rows:
        return [], {}

    from app.services.ocr_service import OCRService

    repo_root = BACKEND_DIR.parent
    ocr = OCRService()
    contracts: dict[str, dict[str, Any]] = {}
    items: list[dict[str, Any]] = []
    for row in rows:
        doc_rel = str(row["doc"])
        doc_id = hashlib.sha256(doc_rel.encode()).hexdigest()[:12]
        if doc_id not in contracts:
            doc_path = repo_root / doc_rel
            text, _, _ = ocr.process_document(str(doc_path))
            contracts[doc_id] = {"doc_id": doc_id, "title": doc_rel, "text": text or ""}
        items.append(
            {
                "id": row["id"],
                "doc_id": doc_id,
                "title": doc_rel,
                "query": row["question"],
                "answerable": bool(row["answerable"]),
                "gold_spans": row.get("gold_spans", []),
            }
        )
    return items, contracts


def main() -> None:
    """CLI entrypoint for Phase 2 retrieval benchmark execution."""
    parser = argparse.ArgumentParser(description="Run Legal Analyzer Phase 2 retrieval evaluation.")
    parser.add_argument("--gold", default=str(BACKEND_DIR / "evals" / "datasets" / "cuad_retrieval_gold.jsonl"))
    parser.add_argument("--contracts-json", default=str(BACKEND_DIR / "evals" / "datasets" / "cuad_contracts_30.json"))
    parser.add_argument("--manual-gold", default=str(BACKEND_DIR / "evals" / "datasets" / "qa_manual.jsonl"))
    parser.add_argument("--contracts", type=int, default=10)
    parser.add_argument("--modes", default="dense,bm25,hybrid,hybrid_rerank")
    parser.add_argument("--chunking", default="A,B,C")
    parser.add_argument("--top-k", type=int, default=10)
    parser.add_argument("--cache-file", default=str(DEFAULT_CACHE_PATH))
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--allow-hash-fallback", action="store_true")
    parser.add_argument("--thresholds", default="")
    parser.add_argument("--output-json", default=str(BACKEND_DIR / "evals" / "reports" / "retrieval_eval.json"))
    parser.add_argument("--output-md", default=str(BACKEND_DIR / "evals" / "reports" / "retrieval_eval.md"))
    args = parser.parse_args()

    modes = [m.strip().lower() for m in args.modes.split(",") if m.strip()]
    chunking_variants = [c.strip().upper() for c in args.chunking.split(",") if c.strip()]

    items, contracts = load_cuad_gold_and_contracts(
        Path(args.gold),
        Path(args.contracts_json),
        max_contracts=args.contracts,
    )
    cache = DiskEmbeddingCache(Path(args.cache_file))
    embed_svc = EmbeddingService(batch_size=15, batch_delay=2.0)

    cuad_report = evaluate_dataset(
        items=items,
        contracts_by_id=contracts,
        modes=modes,
        chunking_variants=chunking_variants,
        cache=cache,
        embed_svc=embed_svc,
        top_k=args.top_k,
        offline=args.offline,
        allow_hash_fallback=args.allow_hash_fallback,
    )

    manual_items, manual_contracts = _load_manual_gold(Path(args.manual_gold))
    manual_report = None
    if manual_items:
        manual_report = evaluate_dataset(
            items=manual_items,
            contracts_by_id=manual_contracts,
            modes=modes,
            chunking_variants=chunking_variants,
            cache=cache,
            embed_svc=embed_svc,
            top_k=args.top_k,
            offline=args.offline,
            allow_hash_fallback=args.allow_hash_fallback,
        )

    cache.save()
    markdown = format_markdown_table(cuad_report, manual_report=manual_report)
    print(markdown)

    out_json = Path(args.output_json)
    out_md = Path(args.output_md)
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_md.parent.mkdir(parents=True, exist_ok=True)

    full_payload = {"cuad_derived": cuad_report, "manual": manual_report}
    with open(out_json, "w", encoding="utf-8") as jf:
        json.dump(full_payload, jf, indent=2)
    with open(out_md, "w", encoding="utf-8") as mf:
        mf.write(markdown)

    if args.thresholds:
        failures = check_thresholds(cuad_report, Path(args.thresholds))
        if failures:
            for msg in failures:
                print(f"THRESHOLD FAILURE: {msg}", file=sys.stderr)
            sys.exit(1)
        print(f"All CI thresholds passed against {args.thresholds}.")


if __name__ == "__main__":
    main()
