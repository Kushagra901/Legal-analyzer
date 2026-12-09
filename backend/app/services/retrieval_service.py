"""
Retrieval service supporting dense, BM25, hybrid (RRF), and fail-open cross-encoder
hybrid rerank modes behind settings.RETRIEVAL_MODE.
"""

from __future__ import annotations

import logging
import re
import uuid
from dataclasses import asdict, dataclass
from typing import Any

from rank_bm25 import BM25Okapi
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.database_models import DocumentChunk, ExtractedText
from app.services.embedding_service import EmbeddingService
from app.services.simplification_service import locate_span

logger = logging.getLogger(__name__)

VALID_RETRIEVAL_MODES = frozenset({"dense", "bm25", "hybrid", "hybrid_rerank"})
TOKEN_REGEX = re.compile(r"[a-z0-9]+")

_reranker_instances: dict[str, Any] = {}
_reranker_warned_models: set[str] = set()


@dataclass
class RetrievedChunk:
    """Structured retrieval result carrying chunk text, offsets, and per-stage scores/ranks."""

    chunk: DocumentChunk
    chunk_id: str
    chunk_index: int
    chunk_text: str
    score: float
    mode_used: str
    start_char: int | None = None
    end_char: int | None = None
    dense_score: float | None = None
    dense_rank: int | None = None
    bm25_score: float | None = None
    bm25_rank: int | None = None
    rrf_score: float | None = None
    rerank_score: float | None = None
    abstention_score: float | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return JSON-serializable stage breakdown without raw ORM objects."""
        data = asdict(self)
        data.pop("chunk", None)
        return data


def tokenize_for_bm25(text_value: str) -> list[str]:
    """Lowercase alphanumeric tokenizer used consistently across BM25 indexing and queries."""
    if not text_value or not isinstance(text_value, str):
        return []
    return TOKEN_REGEX.findall(text_value.lower())


def rank_bm25_texts(query: str, texts: list[str]) -> list[tuple[int, float]]:
    """
    Score and rank texts against query using BM25Okapi.
    Handles single/two-document small corpora safely when Robertson IDF collapses to <= 0.
    Returns list of (index_in_texts, score) sorted descending by score.
    """
    if not query or not query.strip() or not texts:
        return []

    query_tokens = tokenize_for_bm25(query)
    if not query_tokens:
        return []

    corpus_tokens = [tokenize_for_bm25(t) for t in texts]
    if not any(corpus_tokens):
        return []

    bm25 = BM25Okapi(corpus_tokens)
    raw_scores = [float(s) for s in bm25.get_scores(query_tokens)]

    q_set = set(query_tokens)
    scored: list[tuple[int, float]] = []
    for idx, raw_score in enumerate(raw_scores):
        doc_tokens = corpus_tokens[idx]
        if not doc_tokens:
            scored.append((idx, 0.0))
            continue
        # Guard against small-corpus (N=1..2) IDF=0 or negative IDF collapse
        overlap_count = sum(1 for tok in q_set if tok in set(doc_tokens))
        if overlap_count > 0 and raw_score <= 0.0:
            tf_overlap = overlap_count / len(q_set)
            scored.append((idx, round(float(tf_overlap), 6)))
        else:
            scored.append((idx, max(0.0, float(raw_score))))

    scored.sort(key=lambda item: (item[1], -item[0]), reverse=True)
    return scored


def reciprocal_rank_fusion(
    ranked_lists: list[list[str]],
    dense_ranks: dict[str, int] | None = None,
    rrf_k: int = 60,
) -> list[tuple[str, float]]:
    """
    Fuse multiple ranked ID lists using Reciprocal Rank Fusion (Appendix E):
        score = sum over rankers of 1 / (rrf_k + rank_in_ranker)
    where rank starts at 1. Ties break by dense rank ascending, then first-seen order.
    """
    scores: dict[str, float] = {}
    first_seen: dict[str, int] = {}
    seen_counter = 0

    for ranker_list in ranked_lists:
        for rank_idx, item_id in enumerate(ranker_list, start=1):
            if item_id not in first_seen:
                first_seen[item_id] = seen_counter
                seen_counter += 1
            scores[item_id] = scores.get(item_id, 0.0) + (1.0 / (rrf_k + rank_idx))

    dense_lookup = dense_ranks or {}
    fallback_rank = 10**9
    ordered = sorted(
        scores.items(),
        key=lambda kv: (
            -kv[1],
            dense_lookup.get(kv[0], fallback_rank),
            first_seen[kv[0]],
        ),
    )
    return ordered


def compute_chunk_offsets_from_text(
    chunk_texts: list[str],
    full_text: str | None,
) -> list[tuple[int | None, int | None]]:
    """
    Locate (start_char, end_char) character offsets for ordered chunk texts inside
    ExtractedText.content using monotonic cursor progress + locate_span fallback.
    """
    if not chunk_texts:
        return []
    if not full_text:
        return [(None, None) for _ in chunk_texts]

    offsets: list[tuple[int | None, int | None]] = []
    cursor = 0
    for c_text in chunk_texts:
        if not c_text:
            offsets.append((None, None))
            continue

        direct_pos = full_text.find(c_text, max(0, cursor - 250))
        if direct_pos != -1:
            end_pos = direct_pos + len(c_text)
            offsets.append((direct_pos, end_pos))
            cursor = max(cursor, direct_pos + 1)
            continue

        start_pos, end_pos, _method = locate_span(full_text, c_text, fuzzy_threshold=90)
        offsets.append((start_pos, end_pos))
        if start_pos is not None:
            cursor = max(cursor, start_pos + 1)

    return offsets


def _load_cross_encoder(model_name: str) -> Any:
    """Lazily import and load sentence-transformers CrossEncoder (requires requirements-ml.txt)."""
    if model_name in _reranker_instances:
        return _reranker_instances[model_name]

    from sentence_transformers import CrossEncoder

    model = CrossEncoder(model_name)
    _reranker_instances[model_name] = model
    return model


def apply_cross_encoder_rerank(
    query: str,
    candidates: list[RetrievedChunk],
    k: int,
    model_name: str | None = None,
) -> tuple[list[RetrievedChunk], bool]:
    """
    Rerank hybrid candidates with CrossEncoder. Fails open cleanly to candidates[:k]
    if sentence-transformers is absent or model loading/inference fails.
    Returns (selected_chunks, reranked_ok).
    """
    if not candidates or k <= 0:
        return [], False

    target_model = model_name or getattr(
        settings, "RERANKER_MODEL", "cross-encoder/ms-marco-MiniLM-L-6-v2"
    )
    try:
        reranker = _load_cross_encoder(target_model)
        pairs = [(query, c.chunk_text) for c in candidates]
        raw_scores = reranker.predict(pairs)
        scores_list = [float(s) for s in raw_scores]
        if len(scores_list) != len(candidates):
            raise ValueError("Reranker score count mismatch")
    except Exception as exc:
        if target_model not in _reranker_warned_models:
            _reranker_warned_models.add(target_model)
            logger.warning(
                "Cross-encoder reranker unavailable or failed (%s); failing open to hybrid results.",
                type(exc).__name__,
            )
        return candidates[:k], False

    paired = []
    for idx, (cand, r_score) in enumerate(zip(candidates, scores_list, strict=True)):
        cand.rerank_score = r_score
        cand.score = r_score
        cand.mode_used = "hybrid_rerank"
        paired.append((idx, r_score, cand))

    paired.sort(key=lambda item: (-item[1], item[0]))
    return [item[2] for item in paired[:k]], True


def _resolve_mode(mode: str | None) -> str:
    """Resolve requested retrieval mode or configured default, falling back to dense."""
    chosen = (mode if mode is not None else getattr(settings, "RETRIEVAL_MODE", "dense")) or "dense"
    normalized = str(chosen).strip().lower()
    if normalized not in VALID_RETRIEVAL_MODES:
        logger.warning("Unknown RETRIEVAL_MODE '%s'; defaulting to 'dense'.", chosen)
        return "dense"
    return normalized


def _bm25_db_rank(
    db: Session,
    doc_uuid: uuid.UUID,
    query: str,
    top_k: int,
) -> list[tuple[DocumentChunk, float]]:
    """
    Rank chunks belonging strictly to doc_uuid via PostgreSQL tsvector/GIN when on Postgres,
    otherwise using in-memory rank_bm25.BM25Okapi.
    """
    is_postgres = False
    try:
        bind = db.get_bind()
        if bind and bind.dialect.name == "postgresql":
            is_postgres = True
    except Exception:
        pass

    chunks = (
        db.query(DocumentChunk)
        .filter(DocumentChunk.document_id == doc_uuid)
        .order_by(DocumentChunk.chunk_index.asc())
        .all()
    )
    if not chunks:
        return []

    chunk_by_id = {str(c.id): c for c in chunks}

    if is_postgres:
        try:
            rows = db.execute(
                text(
                    """
                    SELECT id, ts_rank_cd(tsv, plainto_tsquery('english', :query)) AS bm25_score
                    FROM document_chunks
                    WHERE document_id = :doc_id
                      AND tsv @@ plainto_tsquery('english', :query)
                    ORDER BY bm25_score DESC
                    LIMIT :limit;
                    """
                ),
                {"doc_id": str(doc_uuid), "query": query, "limit": top_k},
            ).fetchall()
            if rows:
                pg_results: list[tuple[DocumentChunk, float]] = []
                for row in rows:
                    cid = str(row[0])
                    if cid in chunk_by_id:
                        pg_results.append((chunk_by_id[cid], float(row[1] or 0.0)))
                if pg_results:
                    return pg_results[:top_k]
        except Exception as exc:
            logger.warning("PostgreSQL BM25 query failed (%s); falling back to rank_bm25.", exc)

    ranked_indices = rank_bm25_texts(query, [c.chunk_text for c in chunks])
    results: list[tuple[DocumentChunk, float]] = []
    for idx, score in ranked_indices:
        if score <= 0.0:
            continue
        results.append((chunks[idx], score))
        if len(results) >= top_k:
            break
    return results


def _attach_offsets(db: Session, doc_uuid: uuid.UUID, items: list[RetrievedChunk]) -> None:
    """Populate start_char/end_char on retrieved chunks against ExtractedText.content."""
    if not items:
        return
    ext_row = db.query(ExtractedText).filter(ExtractedText.document_id == doc_uuid).first()
    full_text = ext_row.content if ext_row else None
    if not full_text:
        return

    offsets = compute_chunk_offsets_from_text([item.chunk_text for item in items], full_text)
    for item, (start_pos, end_pos) in zip(items, offsets, strict=True):
        item.start_char = start_pos
        item.end_char = end_pos


def retrieve(
    db: Session,
    document_id: uuid.UUID | str,
    query: str,
    k: int = 5,
    mode: str | None = None,
    embedding_service: EmbeddingService | None = None,
) -> list[RetrievedChunk]:
    """
    Retrieve top-k relevant chunks strictly within document_id using the configured
    or overridden mode ('dense', 'bm25', 'hybrid', or 'hybrid_rerank').

    With mode='dense' (the default), delegates straight to EmbeddingService.search_similar_chunks
    preserving identical ranking and similarity scores.
    """
    if k <= 0 or not query or not query.strip():
        return []

    doc_uuid = uuid.UUID(str(document_id)) if not isinstance(document_id, uuid.UUID) else document_id
    active_mode = _resolve_mode(mode)
    embed_svc = embedding_service or EmbeddingService()

    if active_mode == "dense":
        dense_pairs = embed_svc.search_similar_chunks(
            document_id=doc_uuid,
            query_text=query,
            db=db,
            top_k=k,
        )
        dense_top = float(dense_pairs[0][1]) if dense_pairs else 0.0
        results = [
            RetrievedChunk(
                chunk=chunk,
                chunk_id=str(chunk.id),
                chunk_index=chunk.chunk_index,
                chunk_text=chunk.chunk_text,
                score=float(score),
                mode_used="dense",
                dense_score=float(score),
                dense_rank=rank_idx,
                abstention_score=dense_top,
            )
            for rank_idx, (chunk, score) in enumerate(dense_pairs, start=1)
        ]
        _attach_offsets(db, doc_uuid, results)
        return results

    if active_mode == "bm25":
        bm25_pairs = _bm25_db_rank(db, doc_uuid, query, top_k=k)
        bm25_top = float(bm25_pairs[0][1]) if bm25_pairs else 0.0
        results = [
            RetrievedChunk(
                chunk=chunk,
                chunk_id=str(chunk.id),
                chunk_index=chunk.chunk_index,
                chunk_text=chunk.chunk_text,
                score=float(score),
                mode_used="bm25",
                bm25_score=float(score),
                bm25_rank=rank_idx,
                abstention_score=bm25_top,
            )
            for rank_idx, (chunk, score) in enumerate(bm25_pairs, start=1)
        ]
        _attach_offsets(db, doc_uuid, results)
        return results

    # hybrid and hybrid_rerank pull top 20 candidates from dense and bm25 stages
    candidate_k = max(20, k)
    dense_pairs = embed_svc.search_similar_chunks(
        document_id=doc_uuid,
        query_text=query,
        db=db,
        top_k=candidate_k,
    )
    bm25_pairs = _bm25_db_rank(db, doc_uuid, query, top_k=candidate_k)
    dense_top_signal = float(dense_pairs[0][1]) if dense_pairs else 0.0

    chunk_map: dict[str, DocumentChunk] = {}
    dense_ids: list[str] = []
    dense_scores: dict[str, float] = {}
    dense_ranks: dict[str, int] = {}
    for rank_idx, (chunk, score) in enumerate(dense_pairs, start=1):
        cid = str(chunk.id)
        chunk_map[cid] = chunk
        dense_ids.append(cid)
        dense_scores[cid] = float(score)
        dense_ranks[cid] = rank_idx

    bm25_ids: list[str] = []
    bm25_scores: dict[str, float] = {}
    bm25_ranks: dict[str, int] = {}
    for rank_idx, (chunk, score) in enumerate(bm25_pairs, start=1):
        cid = str(chunk.id)
        chunk_map.setdefault(cid, chunk)
        bm25_ids.append(cid)
        bm25_scores[cid] = float(score)
        bm25_ranks[cid] = rank_idx

    fused = reciprocal_rank_fusion([dense_ids, bm25_ids], dense_ranks=dense_ranks, rrf_k=60)
    hybrid_candidates: list[RetrievedChunk] = []
    for cid, rrf_score in fused:
        chunk = chunk_map[cid]
        hybrid_candidates.append(
            RetrievedChunk(
                chunk=chunk,
                chunk_id=cid,
                chunk_index=chunk.chunk_index,
                chunk_text=chunk.chunk_text,
                score=float(rrf_score),
                mode_used="hybrid",
                dense_score=dense_scores.get(cid),
                dense_rank=dense_ranks.get(cid),
                bm25_score=bm25_scores.get(cid),
                bm25_rank=bm25_ranks.get(cid),
                rrf_score=float(rrf_score),
                abstention_score=dense_top_signal,
            )
        )

    if active_mode == "hybrid":
        selected = hybrid_candidates[:k]
        _attach_offsets(db, doc_uuid, selected)
        return selected

    # active_mode == "hybrid_rerank"
    selected, _reranked = apply_cross_encoder_rerank(
        query=query,
        candidates=hybrid_candidates[:20],
        k=k,
    )
    _attach_offsets(db, doc_uuid, selected)
    return selected
