# Phase 2 Report — Evaluation Harness, Hybrid Retrieval & LLM Telemetry (`phase-2-retrieval-evals`)

**Date:** 2026-12-09  
**Stage:** `S3` (Implementation Plan v1.1 Phase 2, Tasks `2.1`–`2.9`; optional Task `2.6` deferred per owner-approved S3 brief)  
**Branch:** `phase-2-retrieval-evals` (branched from `phase-1-explanations` @ `e0e2cbe`)  
**Status:** Owner approved S3 + Task `2.9` follow-up complete — keeping `RETRIEVAL_MODE="dense"` pending owner confirmation to launch **S4 (Phase 3)**.

---

## 1. Commits on `phase-2-retrieval-evals`

1. `38b033d` — `docs(plans): record S2 owner approval and start S3 Phase 2`
2. `86dd5b7` — `phase-2 task 2.1: add LLM telemetry, migration d4e5f6a7b8c9, and admin stats`
3. `42a5eb4` — `phase-2 task 2.3: add retrieval_service and flagged chat retrieval wiring`
4. `9878dab` — `phase-2 task 2.2: build retrieval eval harness, metrics, gold builder, and benchmarks`
5. `1a60eae` — `phase-2 task 2.5-2.7: add cached benchmarks, offline CI evals gate, and threshold tests`
6. `e3ae4d0` — `phase-2 task 2.1: use Core insert and unreachable-backend cooldown in llm_telemetry`
7. `3a1ee43` — `phase-2: add PHASE_2_REPORT.md and update PROGRESS.md`
8. *(Final follow-up commit)* — `phase-2 task 2.9: add dual abstention AUROC, bootstrap CIs, and 50ms latency amendment`

---

## 2. Files Created and Modified (`phase-1-explanations` -> `phase-2-retrieval-evals`)

### Backend Code, Config & Migrations
- **Modified** [requirements.txt](file:///d:/legal/backend/requirements.txt) (`2.3`, Touch-Point `B16`): Pinned `rank-bm25==0.2.2` and `PyYAML==6.0.4` (installed in `.venv`).
- **Created** [requirements-ml.txt](file:///d:/legal/backend/requirements-ml.txt) (`2.3`): Isolated optional `sentence-transformers>=2.6.0,<4.0.0` outside default deployment dependencies.
- **Modified** [config.py](file:///d:/legal/backend/app/core/config.py) (`2.1`, `2.3`, Touch-Point `B3`): Appended `RETRIEVAL_MODE="dense"`, `RERANKER_MODEL="cross-encoder/ms-marco-MiniLM-L-6-v2"`, and `LLM_CALL_LOGGING=True` (`RETRIEVAL_MODE` kept `"dense"` after benchmarking per Section 14).
- **Modified** [database_models.py](file:///d:/legal/backend/app/models/database_models.py) (`2.1`, Touch-Point `B1`): Added `LLMCallLog` (`llm_call_logs`) ORM model with indexed `request_id`, `document_id` (`ON DELETE SET NULL`), `user_id` (`ON DELETE SET NULL`), `tier_used`, and `created_at`.
- **Created** [d4e5f6a7b8c9_add_llm_call_logs_and_tsv.py](file:///d:/legal/backend/alembic/versions/d4e5f6a7b8c9_add_llm_call_logs_and_tsv.py) (`2.1`): Alembic revision `d4e5f6a7b8c9` (`down_revision="c3d4e5f6a7b8"`) creating `llm_call_logs`, 5 indexes, conditional Postgres RLS & `anon` revocation, conditional Postgres `document_chunks.tsv` generated `tsvector` + GIN index, and full `downgrade()`.
- **Created** [llm_telemetry.py](file:///d:/legal/backend/app/services/llm_telemetry.py) (`2.1`): Non-raising SQLAlchemy Core telemetry recorder (`telemetry_context`, `track_llm_call`, `estimate_call_cost_usd`) capturing tier, fallback depth, tokens, latency, and `type(exc).__name__` with a 60s unreachable-backend cooldown and zero prompt/document storage.
- **Modified** [llm_service.py](file:///d:/legal/backend/app/services/llm_service.py) (`2.1`, Touch-Point `B9`): Added `_logged_call` wrapping `_call_claude`, `_call_gemini`, and `_execute_ollama_request`, extracting API token counts without changing transport signatures or breaking existing mocks.
- **Created** [admin_metrics.py](file:///d:/legal/backend/app/api/v1/routers/admin_metrics.py) (`2.1`): Added `GET /api/v1/admin/llm-stats?days=7` reusing `require_admin` and `@limiter.limit("30/minute")`.
- **Modified** [main.py](file:///d:/legal/backend/app/main.py) (`2.1`, Touch-Point `B12`): Mounted `admin_metrics.router` under `/api/v1/admin`.
- **Created** [retrieval_service.py](file:///d:/legal/backend/app/services/retrieval_service.py) (`2.3`): Implemented `retrieve` (`dense` delegating straight to `EmbeddingService.search_similar_chunks`, Postgres `tsv` / SQLite `rank_bm25` filtering positive matches, RRF `sum(1/(60+rank))` `hybrid`, and fail-open lazy `CrossEncoder` `hybrid_rerank`), `compute_chunk_offsets_from_text`, and strict `document_id` scoping.
- **Modified** [chat_service.py](file:///d:/legal/backend/app/services/chat_service.py) (`2.3`, Touch-Point `B8`): Added `ChatService.retrieve_chunks(...)` delegating cleanly to `retrieval_service.retrieve(...)`.
- **Modified** [chat.py](file:///d:/legal/backend/app/api/v1/routers/documents/chat.py) (`2.3`, Approved Touch-Point `B6` Phase 2 addition): Routed chunk lookup through `chat_service.retrieve_chunks(...)` and wrapped LLM Q&A in `telemetry_context(task="chat", ...)`.

### Evaluation Harness, CI & Fixtures
- **Created** [evals/README.md](file:///d:/legal/backend/evals/README.md), [evals/category_queries.yaml](file:///d:/legal/backend/evals/category_queries.yaml) (all 41 `ClauseCategory` names), [evals/metrics.py](file:///d:/legal/backend/evals/metrics.py), [evals/build_cuad_retrieval_gold.py](file:///d:/legal/backend/evals/build_cuad_retrieval_gold.py), [evals/run_retrieval_eval.py](file:///d:/legal/backend/evals/run_retrieval_eval.py) (with `A/B/C` chunking & SHA-256 disk embedding cache refusing to cache hash fallbacks), [evals/run_long_doc_benchmark.py](file:///d:/legal/backend/evals/run_long_doc_benchmark.py), [evals/tools/label_helper.py](file:///d:/legal/backend/evals/tools/label_helper.py), empty [evals/datasets/qa_manual.jsonl](file:///d:/legal/backend/evals/datasets/qa_manual.jsonl).
- **Created (Offline CI & Reports):** [evals/thresholds.yaml](file:///d:/legal/backend/evals/thresholds.yaml), [.github/workflows/evals.yml](file:///d:/legal/.github/workflows/evals.yml), 5-contract cached fixtures (`cuad_ci_5.jsonl`, `cuad_ci_5_contracts.json`, `cuad_ci_5_embeddings.json`), and evaluation report outputs ([retrieval_eval_5.json](file:///d:/legal/backend/evals/reports/retrieval_eval_5.json), [retrieval_eval_5.md](file:///d:/legal/backend/evals/reports/retrieval_eval_5.md), [long_doc_benchmark.json](file:///d:/legal/backend/evals/reports/long_doc_benchmark.json), [ci_offline_eval.json](file:///d:/legal/backend/evals/reports/ci_offline_eval.json), [ci_offline_eval.md](file:///d:/legal/backend/evals/reports/ci_offline_eval.md)).

### Tests Added & Updated
- **Created** [test_retrieval_migration.py](file:///d:/legal/backend/tests/test_retrieval_migration.py): Tests `d4e5f6a7b8c9` upgrade & `c3d4e5f6a7b8` downgrade on fresh SQLite temp DB.
- **Created** [test_llm_telemetry.py](file:///d:/legal/backend/tests/test_llm_telemetry.py): Tests fallback depth (`0`/`1`), real token extraction, zero leaked raw text, non-raising failure suppression, `LLM_CALL_LOGGING=False`, and `GET /api/v1/admin/llm-stats` RBAC (`401`/`403`/`200`).
- **Created** [test_retrieval_service.py](file:///d:/legal/backend/tests/test_retrieval_service.py): Tests RRF math & dense tie-breaks, empty/small-corpus BM25 edge cases, dense delegation, document boundary isolation, cross-encoder rerank & fail-open behavior, and offset calculation.
- **Created** [test_chat_retrieval_flag.py](file:///d:/legal/backend/tests/test_chat_retrieval_flag.py): Proves default `RETRIEVAL_MODE="dense"` returns identical chunks & similarity scores to direct `EmbeddingService.search_similar_chunks`, and `RETRIEVAL_MODE="hybrid"` switches cleanly.
- **Created** [test_eval_metrics.py](file:///d:/legal/backend/tests/test_eval_metrics.py): Hand-computed checks for Appendix E overlap hits, `Recall@k`, `MRR`, `nDCG@10`, AUROC, p50/p95 latency, and `thresholds.yaml` pass/fail behavior.
- **Modified** [test_comprehension_isolation.py](file:///d:/legal/backend/tests/test_comprehension_isolation.py): Extended with non-owner chat blocking across retrieval modes (`403`) and `/api/v1/admin/llm-stats` admin RBAC checks (`403`/`200`).

---

## 3. Schema, Migration & Endpoint Summary

- **Alembic revision added:** `d4e5f6a7b8c9` (`down_revision = "c3d4e5f6a7b8"`).
  - Verified `upgrade head` -> `downgrade c3d4e5f6a7b8` -> re-`upgrade head` cleanly on temporary SQLite databases (`test_retrieval_migration.py`).
  - Not run against live Supabase `.env` `DATABASE_URL`; conditional Postgres SQL (`document_chunks.tsv` generated `tsvector` + GIN index + `llm_call_logs` RLS/policies) checked statically.
- **Pinned / added dependencies:** `rank-bm25==0.2.2`, `PyYAML==6.0.4` (`requirements.txt`); `sentence-transformers>=2.6.0,<4.0.0` (`requirements-ml.txt`, optional).
- **Endpoint added:** `GET /api/v1/admin/llm-stats?days=7` — gated by `require_admin` (`role == "admin"`), `@limiter.limit("30/minute")`, returning `days`, `total_calls`, `success_rate`, `by_tier`, `fallback_rate`, `latency_ms` (`p50`/`p95`), `tokens` (`input`/`output`), and `est_cost_usd`.
- **Approved Plan Amendment (`Task 2.9`) & Default `RETRIEVAL_MODE` Decision:** Per owner-approved Plan Amendment #12 (`PROGRESS.md`), the latency criterion for switching `RETRIEVAL_MODE` was amended from `<= 2x` ratio to **`<= 50 ms` absolute added p95 latency**, combined with the requirement that the paired 95% bootstrap CI for `Recall@5` gain excludes zero (and explicit owner approval). On cached embeddings (`n=71` answerable across `5` contracts), `A:hybrid` added p95 latency (`+10.55 ms`, `14.76 ms - 4.21 ms`) **passes** the `<= 50 ms` gate, **but** the 95% bootstrap CI on `Recall@5 Δ` (`+0.0446 [-0.0352, +0.1268]`) includes zero. Therefore **`RETRIEVAL_MODE` remains `"dense"`**. Computing abstention from the dense top-chunk similarity alongside `hybrid` (`RetrievedChunk.abstention_score`) restores abstention AUROC from `0.4509` (RRF mode score) to **`0.7841`** (`A`) / **`0.8059`** (`B`) / **`0.7894`** (`C`).

---

## 4. Verification Results & Measured Metrics

### 4.1 Code Quality & Automated Suites (Post-Final-Edit on `e3ae4d0`)

| Check | Command | Result |
|---|---|---|
| **Backend Ruff Lint** | `.\.venv\Scripts\ruff.exe check .` | **Passed (`0` errors)** |
| **Backend Full Pytest Suite** | `.\.venv\Scripts\pytest.exe --cov=app --cov-report=term-missing --tb=short -q` | **328 passed, 0 failed**, `78` warnings (`188.47 s`), **83%** coverage (`6,510` stmts, `1,088` miss; `+33.14 s` over Phase 1) |
| **Backend Fast CI Suite** | `.\.venv\Scripts\pytest.exe -m "not slow and not postgres" --cov=app --cov-fail-under=75 -q` | **297 passed, 31 deselected, 0 failed**, `27` warnings (`137.57 s`), **80.28%** coverage |
| **Phase 2 & Migration Suite** | `pytest tests/test_eval_metrics.py tests/test_retrieval_service.py tests/test_chat_retrieval_flag.py tests/test_llm_telemetry.py tests/test_retrieval_migration.py tests/test_comprehension_isolation.py tests/test_alembic_bootstrap.py tests/test_model_indexes.py -q` | **22 passed, 0 failed** (`13.13 s`) |
| **Frontend Typecheck / Lint / Vitest** | `npx tsc --noEmit && npm run lint && npm test` | **Passed:** `tsc` (`0` errors), `eslint` (`0` errors), **Vitest `12` files / `27` passed, `0` failed** (`18.54 s`) |
| **Frontend Production Build** | `npm run build` | **not verified in agent environment** (owner to run locally) |
| **Offline CI Eval Gate (`evals.yml`)** | `python -m evals.run_retrieval_eval --gold evals/fixtures/cuad_ci_5.jsonl ... --offline --thresholds evals/thresholds.yaml` | **Passed** on 5-contract cached fixtures; **failed cleanly with exit code `1`** when `min_recall_at_5` raised to `0.99` |

### 4.2 Retrieval Benchmark (`evals/reports/retrieval_eval_5.json`, 5 CUAD Contracts / 205 Queries / 71 Answerable / 134 Unanswerable)

> **Quota & sample-size caveats:** All vectors below are cached `gemini-embedding-001` embeddings (`n=5` CUAD contracts, `205` total queries = `71` answerable + `134` unanswerable). Expanding from `--contracts 5` (`507` texts) to `--contracts 10` hit Google AI Studio free-tier HTTP `429` daily limits during earlier S3 collection; Task `2.9` re-evaluated the full cached set completely `--offline` with zero API quota used. `hybrid_rerank` failed open cleanly to `hybrid` (`rerank_active: false`) because optional `requirements-ml.txt` (`sentence-transformers`) is not installed. (Separate reference: Phase 1's 12-fault `explain_faults.jsonl` suite is a development set of `n=12` faults and `8` controls.)

| Chunking | Mode | Recall@3 | Recall@5 | Recall@8 | MRR | nDCG@10 | Mode AUROC | Dense Signal AUROC | p50 ms | p95 ms |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **A** (`legal_chunker`) | `dense` *(baseline)* | 0.5563 | 0.6150 | 0.7817 | 0.5232 | 0.5195 | **0.7841** | **0.7841** | 1.49 | **4.21** |
| **A** (`legal_chunker`) | `bm25` | 0.5352 | 0.6127 | 0.8146 | 0.4870 | 0.5117 | 0.6938 | **0.7841** | 7.68 | 15.97 |
| **A** (`legal_chunker`) | `hybrid` | 0.5634 | 0.6596 | 0.7817 | 0.5687 | 0.5612 | 0.4509 | **0.7841** | 7.05 | 14.76 |
| **A** (`legal_chunker`) | `hybrid_rerank` *(fail-open)* | 0.5634 | 0.6596 | 0.7817 | 0.5687 | 0.5612 | 0.4509 | **0.7841** | 8.13 | 17.12 |
| **B** (`fixed_800`) | `dense` | 0.5141 | 0.6033 | 0.6362 | 0.5413 | 0.5344 | **0.8059** | **0.8059** | 8.39 | 20.01 |
| **B** (`fixed_800`) | `bm25` | 0.3674 | 0.4484 | 0.5258 | 0.3699 | 0.3603 | 0.6908 | **0.8059** | 16.43 | 32.94 |
| **B** (`fixed_800`) | `hybrid` | 0.4624 | 0.5012 | 0.6350 | 0.4566 | 0.4675 | 0.4915 | **0.8059** | 16.73 | 39.64 |
| **C** (`heading_prepended`) | `dense` | 0.5399 | 0.6432 | 0.7746 | 0.5562 | 0.5382 | 0.7894 | **0.7894** | 1.44 | **3.35** |
| **C** (`heading_prepended`) | `bm25` | 0.4930 | 0.5986 | **0.8357** | 0.4911 | 0.5140 | 0.6975 | **0.7894** | 5.19 | 10.90 |
| **C** (`heading_prepended`) | **`hybrid`** *(best ranking)* | **0.5728** | **0.6690** | 0.8028 | **0.5817** | **0.5615** | 0.4775 | **0.7894** | 5.04 | 10.92 |

#### Paired 95% Bootstrap Confidence Intervals (`hybrid - dense`, `n=71` answerable across `5` contracts, `2,000` resamples, `seed=42`)

| Chunking | Recall@5 Δ [95% CI] | MRR Δ [95% CI] | nDCG@10 Δ [95% CI] | Added p95 ms (<= 50 ms) | Switch Eligible |
|---|---|---|---|---:|---|
| **A** (`legal_chunker`) | `+0.0446 [-0.0352, +0.1268]` *(includes 0)* | `+0.0455 [-0.0069, +0.1013]` | **`+0.0417 [+0.0058, +0.0781]`** | `+10.55 ms` (**pass**) | **No** |
| **B** (`fixed_800`) | `-0.1021 [-0.1901, -0.0293]` | `-0.0846 [-0.1615, -0.0135]` | `-0.0668 [-0.1254, -0.0139]` | `+19.63 ms` (pass) | **No** |
| **C** (`heading_prepended`) | `+0.0258 [-0.0446, +0.0986]` *(includes 0)* | `+0.0256 [-0.0101, +0.0641]` | `+0.0234 [-0.0062, +0.0542]` | `+7.56 ms` (pass) | **No** |

- **Manual QA set (`evals/datasets/qa_manual.jsonl`):** `0` items (left empty with schema & [label_helper.py](file:///d:/legal/backend/evals/tools/label_helper.py) per master prompt; owner to label ~40 items + 20% re-label agreement).

### 4.3 Long-Document Benchmark (`evals/reports/long_doc_benchmark.json`, 25 Shifted Queries Each)

| Scale | Strategy | Recall@5 | MRR | nDCG@10 | p95 ms | Est. Input Tokens / Query | Est. Cost USD / Query (Gemini) | Notes |
|---|---|---|---|---|---|---|---|---|
| **50 pages** (`156,670` chars, `52.2p`, `57` chunks) | `S1` whole-doc | 1.0 *(window proxy)* | — | — | — | 39,167 | \$0.002998 | Fits Gemini context; exceeds Ollama `num_ctx=4096` |
| **50 pages** | `S2` dense | 0.2400 | **0.2133** | 0.1633 | 14.44 | 3,221 | \$0.000302 | ~12.2x token reduction vs `S1` |
| **50 pages** | `S3` hybrid_rerank *(fail-open to hybrid)* | **0.3267** | 0.1947 | **0.1752** | 38.46 | 3,934 | \$0.000355 | +0.0867 Recall@5 over `S2` at 50p |
| **100 pages** (`460,527` chars, `153.5p`, `156` chunks) | `S1` whole-doc | 1.0 *(window proxy)* | — | — | — | 115,131 | \$0.008695 | Fits Gemini context; exceeds Ollama `num_ctx=4096` |
| **100 pages** | `S2` dense | **0.2400** | **0.1433** | **0.1369** | 21.63 | 3,419 | \$0.000316 | Beats un-reranked `S3` at 100p |
| **100 pages** | `S3` hybrid_rerank *(fail-open to hybrid)* | 0.1600 | 0.1200 | 0.1037 | 61.68 | 4,055 | \$0.000364 | Un-reranked BM25 diluted across multi-contract boilerplate |

### 4.4 Section 7.9 Acceptance Checklist

| Criterion | Status | Evidence |
|---|---|---|
| CUAD gold built (`build_cuad_retrieval_gold.py`) & `qa_manual.jsonl` + tooling (`label_helper.py`) | **Passed (CUAD built; manual tooling ready, awaiting owner labels)** | Generated 1,230 items / 30 contracts (`seed=42`); tested `label_helper.py` on `sample-nda-test-document.pdf`; `qa_manual.jsonl` left empty without invented labels |
| `run_retrieval_eval.py` compares 4 modes & chunking `A/B/C`; `dense+A` baseline recorded before default switch | **Passed (5 contracts)** | `retrieval_eval_5.json` (`12` combinations); `--contracts 10` hit Gemini `429` daily cap |
| Mode switch rule strictly applied (Task 2.9 Plan Amendment: `<= 50 ms` added p95 + CI excludes 0) | **Passed (`RETRIEVAL_MODE` kept `"dense"`)** | `A:hybrid` added p95 (`+10.55 ms`) passes `<= 50 ms`, **but** `Recall@5 Δ` 95% CI `[-0.0352, +0.1268]` includes zero on `n=71 / 5` contracts |
| `llm_call_logs` and `GET /api/v1/admin/llm-stats` record telemetry & fallback rate | **Passed** | Verified in `test_llm_telemetry.py` (`2/3` mocked fallback rate, `$0.000135` tracked, `401/403/200` RBAC); live Supabase/Postgres write path static-checked only |
| Offline CI eval job passes & fails on deliberate regression | **Passed** | `evals.yml` offline run passed (`task-2478`); deliberate regression exited `1`; threshold tests in `test_eval_metrics.py` |
| Existing suite green; migration downgrade works | **Passed** | Full `pytest` **328 passed**, `ruff` `0` errors, Vitest **27/27 passed**, `d4e5f6a7b8c9` upgrade/downgrade green on SQLite |

---

## 5. Known Limitations & Next Gate

- **`qa_manual.jsonl` owner labeling:** Currently `0` manual items (`qa_manual.jsonl` empty; zero fabricated gold labels). Run `cd backend && .\.venv\Scripts\python.exe -m evals.tools.label_helper --doc test-documents/<file>` to label ~40 items (+20% second-labeler check via `--validate evals/datasets/qa_manual.jsonl`).
- **Sample size constrained by Gemini `429` quota:** Real cached CUAD retrieval benchmark covers `5` contracts (`205` queries); expanding to `10` or `30` contracts can resume seamlessly using `evals/fixtures/embeddings/gemini_cache.json` once quota resets.
- **Cross-encoder reranker not installed in `.venv`:** `sentence-transformers` is isolated to `backend/requirements-ml.txt` per Plan Section 12, so `hybrid_rerank` tested real fail-open fallback (`hybrid` results) and mocked reranking in `test_retrieval_service.py`.
- **No local Postgres container / `npm run build`:** Same environment limits as Phase 1 — `d4e5f6a7b8c9` SQLite migration tested while Postgres `tsv`/GIN/RLS SQL was static-checked; `cd frontend && npm run build` stays for local owner run.
- **Deferred optional Task 2.6:** CUAD recall tuning was skipped cleanly per approved S3 Stage Brief.
- **CUAD licensing note:** Commit `1a60eae` includes the 5-contract CI fixture subset (`cuad_ci_5*`) derived from CUAD v1 (`CC BY 4.0`); review attribution before pushing publicly.
- **Next Action Required:** Confirm keeping **`RETRIEVAL_MODE="dense"`** (per `Recall@5 Δ` 95% CI `[-0.0352, +0.1268]` including zero on `n=71 / 5` contracts) and authorize starting **S4 (Phase 3)** on `phase-3-verification` under the approved Phase 3 scope (include `3.6`, skip `3.4`/`3.5`).
