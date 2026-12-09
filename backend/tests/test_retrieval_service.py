"""
Unit and integration tests for retrieval_service:
RRF math, dense delegation, SQLite BM25 fallback, fail-open cross-encoder rerank,
offset computation, edge cases, and document boundary isolation.
"""

from __future__ import annotations

import uuid
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.core.database import Base
from app.models.database_models import Document, DocumentChunk, ExtractedText, User
from app.services import retrieval_service
from app.services.embedding_service import EmbeddingService
from app.services.retrieval_service import (
    compute_chunk_offsets_from_text,
    rank_bm25_texts,
    reciprocal_rank_fusion,
    retrieve,
)


@pytest.fixture()
def retrieval_db():
    """Isolated SQLite :memory: session with sample chunks for retrieval tests."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = SessionLocal()

    user = User(id=uuid.uuid4(), email="owner@example.com", role="user")
    doc_a = Document(id=uuid.uuid4(), user_id=user.id, filename="a.pdf", status="completed")
    doc_b = Document(id=uuid.uuid4(), user_id=user.id, filename="b.pdf", status="completed")
    full_text_a = (
        "Section 1 Confidentiality. Recipient must keep secrets for five years.\n\n"
        "Section 2 Payment. Customer shall pay INR 5,00,000 within 30 days of invoice.\n\n"
        "Section 3 Governing Law. This Agreement is governed by the laws of Delaware.\n\n"
        "Section 4 Indemnification. Provider indemnifies against third party IP claims."
    )
    ext_a = ExtractedText(id=uuid.uuid4(), document_id=doc_a.id, content=full_text_a, method="native")
    db.add_all([user, doc_a, doc_b, ext_a])

    embed_svc = EmbeddingService(api_key="")
    chunks_a_texts = [
        "Section 1 Confidentiality. Recipient must keep secrets for five years.",
        "Section 2 Payment. Customer shall pay INR 5,00,000 within 30 days of invoice.",
        "Section 3 Governing Law. This Agreement is governed by the laws of Delaware.",
        "Section 4 Indemnification. Provider indemnifies against third party IP claims.",
    ]
    for idx, c_text in enumerate(chunks_a_texts):
        db.add(
            DocumentChunk(
                id=uuid.uuid4(),
                document_id=doc_a.id,
                chunk_index=idx,
                chunk_text=c_text,
                embedding=embed_svc._generate_fallback_embedding(c_text),
            )
        )

    db.add(
        DocumentChunk(
            id=uuid.uuid4(),
            document_id=doc_b.id,
            chunk_index=0,
            chunk_text="SECRET_OTHER_DOC governed by Delaware invoice 5,00,000",
            embedding=embed_svc._generate_fallback_embedding("other doc"),
        )
    )
    db.commit()

    try:
        yield db, doc_a, doc_b, embed_svc
    finally:
        db.close()
        engine.dispose()


def test_reciprocal_rank_fusion_exact_math_and_dense_tiebreak():
    """Verify exact 1 / (60 + rank) RRF scoring and dense rank tie-breaking."""
    dense_list = ["c1", "c2", "c3"]
    bm25_list = ["c2", "c1", "c4"]
    dense_ranks = {"c1": 1, "c2": 2, "c3": 3}

    fused = reciprocal_rank_fusion([dense_list, bm25_list], dense_ranks=dense_ranks, rrf_k=60)
    score_map = dict(fused)

    expected_c1 = (1.0 / 61.0) + (1.0 / 62.0)
    expected_c2 = (1.0 / 62.0) + (1.0 / 61.0)
    expected_c3 = 1.0 / 63.0
    expected_c4 = 1.0 / 63.0

    assert score_map["c1"] == pytest.approx(expected_c1, rel=1e-9)
    assert score_map["c2"] == pytest.approx(expected_c2, rel=1e-9)
    assert score_map["c3"] == pytest.approx(expected_c3, rel=1e-9)
    assert score_map["c4"] == pytest.approx(expected_c4, rel=1e-9)

    # c1 and c2 tie mathematically -> dense rank breaks tie cleanly (c1 rank 1 before c2 rank 2)
    ordered_ids = [cid for cid, _ in fused]
    assert ordered_ids[:2] == ["c1", "c2"]
    # c3 (dense rank 3) beats c4 (not in dense) on tie
    assert ordered_ids[2:] == ["c3", "c4"]


def test_empty_inputs_and_small_corpus_bm25():
    """Handle empty queries, empty chunk lists, and 1-chunk BM25 IDF edge cases."""
    assert rank_bm25_texts("", ["chunk one"]) == []
    assert rank_bm25_texts("confidentiality", []) == []

    single_ranked = rank_bm25_texts("five years", ["Keep confidential for five years."])
    assert len(single_ranked) == 1
    assert single_ranked[0][0] == 0
    assert single_ranked[0][1] > 0.0


def test_dense_mode_delegates_to_embedding_service(retrieval_db):
    """Mode='dense' calls EmbeddingService.search_similar_chunks directly and returns offsets."""
    db, doc_a, _, _ = retrieval_db
    mock_chunk = db.query(DocumentChunk).filter(DocumentChunk.document_id == doc_a.id).first()
    mock_embed = MagicMock(spec=EmbeddingService)
    mock_embed.search_similar_chunks.return_value = [(mock_chunk, 0.91)]

    results = retrieve(db=db, document_id=doc_a.id, query="governing law", k=3, mode="dense", embedding_service=mock_embed)
    mock_embed.search_similar_chunks.assert_called_once_with(
        document_id=doc_a.id,
        query_text="governing law",
        db=db,
        top_k=3,
    )
    assert len(results) == 1
    assert results[0].chunk_id == str(mock_chunk.id)
    assert results[0].dense_score == pytest.approx(0.91)
    assert results[0].dense_rank == 1
    assert results[0].mode_used == "dense"
    assert results[0].start_char is not None and results[0].end_char is not None


def test_bm25_and_hybrid_modes_isolate_documents_and_score_keywords(retrieval_db):
    """BM25 and hybrid rank matching keywords top-1 and never leak chunks from other documents."""
    db, doc_a, _, embed_svc = retrieval_db

    assert retrieve(db=db, document_id=doc_a.id, query="", k=5, mode="bm25") == []

    bm25_res = retrieve(
        db=db,
        document_id=doc_a.id,
        query="Delaware governing law",
        k=3,
        mode="bm25",
        embedding_service=embed_svc,
    )
    assert len(bm25_res) >= 1
    assert "Delaware" in bm25_res[0].chunk_text
    assert all("SECRET_OTHER_DOC" not in item.chunk_text for item in bm25_res)
    assert bm25_res[0].bm25_rank == 1

    hybrid_res = retrieve(
        db=db,
        document_id=doc_a.id,
        query="invoice 5,00,000 payment",
        k=4,
        mode="hybrid",
        embedding_service=embed_svc,
    )
    assert len(hybrid_res) == 4
    assert all("SECRET_OTHER_DOC" not in item.chunk_text for item in hybrid_res)
    assert all(item.rrf_score is not None for item in hybrid_res)
    assert "5,00,000" in hybrid_res[0].chunk_text

    # Abstention signal uses dense top-chunk similarity even when retrieving in hybrid mode
    dense_top = retrieve(
        db=db,
        document_id=doc_a.id,
        query="invoice 5,00,000 payment",
        k=1,
        mode="dense",
        embedding_service=embed_svc,
    )[0].score
    assert all(item.abstention_score == pytest.approx(dense_top) for item in hybrid_res)


def test_hybrid_rerank_uses_cross_encoder_and_fails_open(retrieval_db):
    """hybrid_rerank reorders via CrossEncoder when present and fails open to hybrid if missing."""
    db, doc_a, _, embed_svc = retrieval_db

    retrieval_service._reranker_instances.clear()
    with patch.object(retrieval_service, "_load_cross_encoder", side_effect=ImportError("no sentence_transformers")):
        fallback_res = retrieve(
            db=db,
            document_id=doc_a.id,
            query="indemnifies third party IP",
            k=2,
            mode="hybrid_rerank",
            embedding_service=embed_svc,
        )
    assert len(fallback_res) == 2
    assert all(item.mode_used == "hybrid" for item in fallback_res)
    assert all(item.rerank_score is None for item in fallback_res)

    fake_reranker = MagicMock()
    # Give highest cross-encoder score to whichever chunk mentions Indemnification
    fake_reranker.predict.side_effect = lambda pairs: [
        9.5 if "Indemnification" in text else 0.1 for _, text in pairs
    ]
    with patch.object(retrieval_service, "_load_cross_encoder", return_value=fake_reranker):
        reranked_res = retrieve(
            db=db,
            document_id=doc_a.id,
            query="indemnifies third party IP",
            k=2,
            mode="hybrid_rerank",
            embedding_service=embed_svc,
        )
    assert len(reranked_res) == 2
    assert "Indemnification" in reranked_res[0].chunk_text
    assert reranked_res[0].mode_used == "hybrid_rerank"
    assert reranked_res[0].rerank_score == pytest.approx(9.5)


def test_unknown_retrieval_mode_and_offset_helper(retrieval_db, monkeypatch):
    """Unknown mode falls back safely to dense; offset helper locates spans accurately."""
    db, doc_a, _, embed_svc = retrieval_db
    monkeypatch.setattr(settings, "RETRIEVAL_MODE", "nonexistent_mode")
    res = retrieve(db=db, document_id=doc_a.id, query="Delaware", k=2, embedding_service=embed_svc)
    assert len(res) == 2
    assert res[0].mode_used == "dense"

    text_body = "Alpha clause here. Beta clause here."
    offsets = compute_chunk_offsets_from_text(["Alpha clause here.", "Beta clause here."], text_body)
    assert offsets[0] == (0, 18)
    assert text_body[offsets[1][0] : offsets[1][1]] == "Beta clause here."
