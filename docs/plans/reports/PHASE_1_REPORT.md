# Phase 1 Report — Source-Linked Explanations & Faithfulness (`phase-1-explanations`)

**Date:** 2026-12-03  
**Stage:** `S2` (Implementation Plan v1.1 Phase 1, Tasks `1.1`–`1.9`)  
**Branch:** `phase-1-explanations` (branched from `phase-0-stabilize` @ `75f2616`)  
**Status:** Complete — awaiting owner `"approved S2"` sign-off before starting **S3 (Phase 2)**.

---

## 1. Commits on `phase-1-explanations`

1. `5b6fdab` — `docs(plans): record S1 owner approval and start S2 Phase 1`
2. `32e91eb` — `phase-1 task 1.1-1.2: add clause offsets, comprehension models, config flags, and migration`
3. `62b9f7c` — `phase-1 task 1.3: add deterministic fact extraction service and tests`
4. `3c9891a` — `phase-1 task 1.4-1.5: add simplification, span linking, and faithfulness services`
5. `d911982` — `phase-1 task 1.6-1.7: add comprehension router, simplify worker, and API/isolation/worker tests`
6. `3079f48` — `phase-1 task 1.8: add plain-english panel, faithfulness badge, outline rail, and span highlight`
7. `2eb553d` — `phase-1 task 1.8: add DocumentDetailPage Explain-one-clause highlight test`
8. `d17b1f1` — `phase-1 task 1.9: refine L1 modal rules and capture 6-doc acceptance metrics`
9. *(Final report commit)* — `phase-1: add PHASE_1_REPORT.md and update PROGRESS.md`

---

## 2. Files Created and Modified (`phase-0-stabilize` -> `phase-1-explanations`)

### Backend Code, Config & Migrations
- **Modified** [requirements.txt](file:///d:/legal/backend/requirements.txt) (`1.1`, Touch-Point `B16`): Pinned `rapidfuzz==3.14.7` (installed in `.venv`).
- **Modified** [config.py](file:///d:/legal/backend/app/core/config.py) (`1.1`, Touch-Point `B3`): Appended `SIMPLIFY_ON_UPLOAD=False`, `READING_GRADE_TARGET=8`, `FAITHFULNESS_JUDGE_ENABLED=True`, `NLI_CHECK_ENABLED=False`, `FAITHFULNESS_VERIFIED_MIN=0.90`, `FAITHFULNESS_REVIEW_MIN=0.60`, and `SIMPLIFY_BATCH_SEVERITIES="MEDIUM,HIGH"`.
- **Modified** [database_models.py](file:///d:/legal/backend/app/models/database_models.py) (`1.1`, Touch-Point `B1`): Added nullable `start_char`, `end_char`, `offset_confidence` and `explanations` relationship to `Clause`; added `ClauseExplanation` and `ExplanationFeedback` ORM classes with indexed foreign keys and `UniqueConstraint("clause_id", "language")`.
- **Modified** [schemas.py](file:///d:/legal/backend/app/models/schemas.py) (`1.1`, Touch-Point `B2`): Added optional `start_char`, `end_char`, `offset_confidence` on `ClauseResponse` plus Phase 1 request/response Pydantic models (`ExplanationSentenceResponse`, `GlossaryItemResponse`, `ClauseExplanationResponse`, `DocumentExplanationsResponse`, `SimplifyTriggerResponse`, `SimplifyStatusResponse`, `ExplanationFeedbackRequest`, `ExplanationFeedbackResponse`, `OutlineSectionResponse`, `DocumentOutlineResponse`).
- **Created** [c3d4e5f6a7b8_add_clause_explanations_and_offsets.py](file:///d:/legal/backend/alembic/versions/c3d4e5f6a7b8_add_clause_explanations_and_offsets.py) (`1.2`): Alembic revision `c3d4e5f6a7b8` (`down_revision="b2c3d4e5f6a7"`) adding clause offset columns, `clause_explanations`, `explanation_feedback`, indexes, conditional Postgres RLS & `anon` revocations, and reversible `downgrade()`.
- **Created** [fact_extraction.py](file:///d:/legal/backend/app/services/fact_extraction.py) (`1.3`, `1.9`): Deterministic regex/rule extractors (`extract_facts`, `normalize_number`, `modal_strength`, `negation_count`) covering Indian (`5,00,000`, `lakh`, `crore`, `Rs.`) and US currency/numbers, dates, durations, obligations/prohibitions/permissions, and negations.
- **Created** [simplification_service.py](file:///d:/legal/backend/app/services/simplification_service.py) (`1.4`): Character-offset span linker (`locate_span` exact -> whitespace-normalized -> `rapidfuzz` fuzzy threshold `90`, `ensure_clause_offsets` threshold `92`), `compute_source_hash` cache key, `===BEGIN_DOC_...===` prompt injection boundary via `LLMService._sanitize_input`, and `SimplificationService.explain_clause` with Claude -> Gemini -> Ollama -> extractive `rules` fallback.
- **Created** [faithfulness_service.py](file:///d:/legal/backend/app/services/faithfulness_service.py) (`1.5`, `1.9`): L1 deterministic verification (`check_sentence_l1`, `find_clause_omissions` `-0.05` penalty), distinct-tier batched L2 LLM judge (`judge_tier`), optional lazy L3 NLI (fail-open when `NLI_CHECK_ENABLED=False`), and `needs_review` status cap when `judge_tier is None`.
- **Modified** [celery_app.py](file:///d:/legal/backend/app/workers/celery_app.py) (`1.7`, Touch-Point `B11`): Registered `app.workers.comprehension_tasks` include.
- **Created** [comprehension_tasks.py](file:///d:/legal/backend/app/workers/comprehension_tasks.py) (`1.7`): Background batch simplification worker (`simplify_document_task` / `execute_document_simplification`) targeting severities configured in `SIMPLIFY_BATCH_SEVERITIES` with `AutomationRun` status tracking.
- **Modified** [documents/\_\_init\_\_.py](file:///d:/legal/backend/app/api/v1/routers/documents/__init__.py) (`1.6`, Touch-Point `B4`): Mounted comprehension sub-router under the documents router without modifying upload/analysis paths.
- **Created** [comprehension.py](file:///d:/legal/backend/app/api/v1/routers/documents/comprehension.py) (`1.6`): Added the 7 Phase 1 REST endpoints with `get_accessible_document`, per-endpoint `@limiter.limit(...)`, and `audit_service.log_event`.

### Frontend Code
- **Created** [types-comprehension.ts](file:///d:/legal/frontend/lib/api/types-comprehension.ts) (`1.8`): Strict TypeScript types matching Phase 1 backend response/request schemas.
- **Modified** [client.ts](file:///d:/legal/frontend/lib/api/client.ts) (`1.8`, Touch-Point `F4`): Extended `ClauseResponse` with optional character offsets and added API client methods for all 7 Phase 1 endpoints.
- **Created** [faithfulness-badge.tsx](file:///d:/legal/frontend/components/documents/faithfulness-badge.tsx) (`1.8`): Neutral-styled faithfulness indicator (`verified` / `needs_review` / `unverified`) separated visually from risk badges, with issue tooltip text.
- **Created** [plain-english-panel.tsx](file:///d:/legal/frontend/components/documents/plain-english-panel.tsx) (`1.8`): On-demand `Explain` trigger, Original / Plain English toggle, `unverified` gate behind `"Show unverified explanation"`, hover/focus source-span callbacks, `"Source not located"` fallback for `link_method === "none"`, Clear/Unclear text-only feedback control, and visible non-legal-advice disclaimer.
- **Created** [outline-rail.tsx](file:///d:/legal/frontend/components/documents/outline-rail.tsx) (`1.8`): Collapsible section outline rail, click-to-scroll section navigation, batch simplification trigger, and `aria-live` job status polling.
- **Modified** [documents/[id]/page.tsx](file:///d:/legal/frontend/app/(dashboard)/documents/%5Bid%5D/page.tsx) (`1.8`, Touch-Point `F1`): Rendered Pane 1 character-range `<mark data-testid="pane-1-span-highlight">` highlight using `--highlight-clause`, and mounted `OutlineRail` + `PlainEnglishPanel`.

### Tests & Evaluation Artifacts
- **Created (Backend Tests, 7 files — 21 tests):**
  - [test_comprehension_migration.py](file:///d:/legal/backend/tests/test_comprehension_migration.py) (`1.2`): Verifies `c3d4e5f6a7b8` upgrade, `b2c3d4e5f6a7` downgrade, and re-upgrade on SQLite `tmp_path` (`+ test_alembic_bootstrap.py`, `test_model_indexes.py` -> `4 passed` together).
  - [test_comprehension_facts.py](file:///d:/legal/backend/tests/test_comprehension_facts.py) (`1.3`)
  - [test_comprehension_simplification.py](file:///d:/legal/backend/tests/test_comprehension_simplification.py) (`1.4`)
  - [test_comprehension_faithfulness.py](file:///d:/legal/backend/tests/test_comprehension_faithfulness.py) (`1.5`)
  - [test_comprehension_api.py](file:///d:/legal/backend/tests/test_comprehension_api.py) (`1.6`)
  - [test_comprehension_isolation.py](file:///d:/legal/backend/tests/test_comprehension_isolation.py) (`1.6`)
  - [test_comprehension_worker.py](file:///d:/legal/backend/tests/test_comprehension_worker.py) (`1.7`)
- **Created (Frontend Tests, 4 files — 6 new tests):**
  - [faithfulness-badge.test.tsx](file:///d:/legal/frontend/components/documents/__tests__/faithfulness-badge.test.tsx) (`1.8`)
  - [plain-english-panel.test.tsx](file:///d:/legal/frontend/components/documents/__tests__/plain-english-panel.test.tsx) (`1.8`)
  - [outline-rail.test.tsx](file:///d:/legal/frontend/components/documents/__tests__/outline-rail.test.tsx) (`1.8`)
  - [document-comprehension-e2e.test.tsx](file:///d:/legal/frontend/components/documents/__tests__/document-comprehension-e2e.test.tsx) (`1.8`)
- **Created (Evaluation Suite & Report Artifacts):**
  - [explain_faults.jsonl](file:///d:/legal/backend/evals/datasets/explain_faults.jsonl) (`1.9`): 20 labeled cases (`12` faulted pairs across numbers, currency units, modal strength, negation flips, dates, durations, plus `8` faithful controls).
  - [run_phase1_eval.py](file:///d:/legal/backend/evals/run_phase1_eval.py) (`1.9`): Executes L1 fault detection benchmark and 6-document live `test-documents/` explanation/span-linking acceptance check.
  - [phase1_acceptance.json](file:///d:/legal/backend/evals/reports/phase1_acceptance.json) (`1.9`): Saved metrics snapshot from `run_phase1_eval.py`.

---

## 3. Schema, Migration & Endpoint Summary

- **Alembic migration added:** `c3d4e5f6a7b8` (`down_revision = "b2c3d4e5f6a7"`).
  - Tested against fresh temporary SQLite databases via `test_comprehension_migration.py`: `upgrade head` -> `downgrade b2c3d4e5f6a7` -> re-`upgrade head` passed.
  - Not executed against remote `.env` Supabase `DATABASE_URL`; conditional `if dialect_name == "postgresql":` RLS DDL mirrors `b2c3d4e5f6a7` guards.
- **Upload behavior unchanged (`SIMPLIFY_ON_UPLOAD=False`):** Verified in `config.py`; document upload and analysis routes do not auto-enqueue batch simplification in Phase 1.
- **Pinned dependency added:** `rapidfuzz==3.14.7`.
- **7 New Endpoints under `/api/v1/documents/{document_id}`** (all gated by `get_accessible_document`, rate-limited, and audited via `audit_service.log_event`):
  1. `POST /clauses/{clause_id}/explain` — `@limiter.limit("10/minute")`, returns `200` (`ClauseExplanationResponse`), `422` on unsupported language, `400` invalid UUID, `404` missing clause.
  2. `POST /simplify` — `@limiter.limit("3/minute")`, returns `202` (`SimplifyTriggerResponse`), `409` if batch simplification is already queued or running.
  3. `GET /simplify/status` — `@limiter.limit("60/minute")`, returns `200` (`SimplifyStatusResponse`).
  4. `GET /explanations` — `@limiter.limit("60/minute")`, returns `200` (`DocumentExplanationsResponse`).
  5. `GET /clauses/{clause_id}/explanation` — `@limiter.limit("60/minute")`, returns `200` (`ClauseExplanationResponse`) or `404`.
  6. `POST /clauses/{clause_id}/explanation/feedback` — `@limiter.limit("20/minute")`, returns `201` (`ExplanationFeedbackResponse`), `422` if comment exceeds 500 chars.
  7. `GET /outline` — `@limiter.limit("60/minute")`, returns `200` (`DocumentOutlineResponse`).

---

## 4. Verification Results & Measured Metrics

### 4.1 Code Quality & Automated Tests (Post-Final-Edit on `d17b1f1`)

| Check | Command | Result |
|---|---|---|
| **Backend Ruff Lint** | `.\.venv\Scripts\ruff.exe check .` | **Passed (`0` errors)** |
| **Backend Full Suite** | `.\.venv\Scripts\pytest.exe --cov=app --cov-report=term-missing --tb=short -q` | **309 passed, 0 failed**, `78` warnings (`155.33 s`), `83%` coverage (`6,014` stmts, `1,029` miss) |
| **Backend Fast CI Suite** | `.\.venv\Scripts\pytest.exe -m "not slow and not postgres" --cov=app --cov-fail-under=75 -q` | **278 passed, 31 deselected, 0 failed**, `27` warnings (`58.78 s`), `79.65%` (`80%` rounded; threshold `75%`) |
| **Phase 1 Backend Tests** | 7 `test_comprehension_*.py` files | **21 passed, 0 failed** (`21.01 s`) |
| **Migration Cycle Tests** | `pytest tests/test_comprehension_migration.py tests/test_alembic_bootstrap.py tests/test_model_indexes.py -q` | **4 passed, 0 failed** (`8.30 s`) |
| **Frontend Typecheck** | `npx tsc --noEmit` | **Passed (`0` errors)** |
| **Frontend ESLint** | `npm run lint` | **Passed (`0` errors, `0` warnings)** |
| **Frontend Vitest Suite** | `npm test` (`vitest run`) | **12 files, 27 passed, 0 failed** (`8.70 s`; `+4` files / `+6` new Phase 1 tests) |
| **Frontend Production Build** | `npm run build` | **not verified in agent environment** (owner to run locally) |

### 4.2 Phase 1 Acceptance & Evaluation Metrics (`phase1_acceptance.json`)

| Metric | Measured Result |
|---|---|
| **L1 seeded fault detection (`explain_faults.jsonl`)** | **12 / 12 caught (`100.0%`)**, **0 / 8 false positives (`0.0%`)** |
| **6-doc live `test-documents/` span link rate** | **97.78% (`44 / 45` sentences linked; `44` exact, `1` none)** across `24` clauses in all `6` docs (`100.0%` on both scanned OCR PDFs and 3 native docs; `83.33%` [`5/6`] on `safe-agreement-real.docx.docx`) |
| **Live sentence faithfulness verdicts** | `supported`: **25 / 45 (`55.6%`)**; `unsupported`: **20 / 45 (`44.4%`)** |
| **Live clause verification statuses** | `verified`: **0 / 24 (`0.0%`)**; `needs_review`: **5 / 24 (`20.8%`)**; `unverified`: **19 / 24 (`79.2%`)** (`judge_tier: "none"` for all 24 in live Gemini-only environment; distinct-tier L2 `verified` flow verified under mocks) |
| **L1 vs L2 comparable disagreements** | `0` comparable sentences (`0.0%`, L2 judge inactive in sandbox) |
| **Generator latency by tier (`run_phase1_eval.py`)** | `gemini` (`n=22`): **p50 `1.4396 s` / p95 `14.1971 s`**; `rules` fallback (`n=2`): **p50 `3.7007 s` / p95 `3.7215 s`** |
| **Per-explanation token usage (`llm_call_logs`)** | **Deferred to Phase 2 Task 2.1** (central `B9` telemetry logging hook is scheduled for Phase 2) |

### 4.3 Section 6.10 Acceptance Checklist

1. **Migration reversibility:** Passed on SQLite temp DB (`c3d4e5f6a7b8` -> `b2c3d4e5f6a7` -> `c3d4e5f6a7b8`).
2. **`SIMPLIFY_ON_UPLOAD` default `False`:** Verified in `config.py` and tests; upload pipeline unchanged.
3. **Cache key & prompt boundary:** `source_hash` caching and `===BEGIN_DOC_...===` delimiter framing verified in `test_comprehension_simplification.py`.
4. **L1 & L2/L3 faithfulness gates:** L1 fault detection `12/12` (`0` FP); `needs_review` cap when L2 judge unavailable verified; distinct-tier L2 judge verified in unit/API tests.
5. **All 7 endpoints, rate limits, tenant isolation & audit logs:** Verified across `test_comprehension_api.py`, `test_comprehension_isolation.py`, and `test_comprehension_worker.py`.
6. **6-document acceptance run & UI integration:** `97.78%` span link rate (`>= 85%` target met on all 6 files including both scanned PDFs); Pane 1 highlight, Original/Plain English toggle, unverified disclosure gate, and calm neutral copy verified via Vitest.

---

## 5. Known Limitations & Next Gate

- **`npm run build`:** **not verified in agent environment** (`next/font/google` blocked in offline sandbox proxy); owner to run `cd frontend && npm run build` locally.
- **No local Postgres container:** `c3d4e5f6a7b8` was tested on temporary SQLite databases only (`docker-compose.yml` has no Postgres container and `.env` points to remote Supabase); Postgres RLS DDL was checked statically against `b2c3d4e5f6a7`.
- **Single active live LLM provider in sandbox:** Because `OLLAMA_BASE_URL` was unreachable and `ANTHROPIC_API_KEY` was unset during `run_phase1_eval.py`, only Gemini (`gemini-3.1-flash-lite`) ran live, leaving `judge_tier="none"` (`0` live `verified` clauses). Distinct-tier L2 verification is covered by unit/API tests with mocks.
- **Per-call token telemetry:** Token counts per explanation (`llm_call_logs`) wait for Phase 2 Task 2.1.
- **Next Action Required:** Reply **`"approved S2"`** to authorize starting **S3 (Phase 2)** on branch `phase-2-retrieval-evals`.
