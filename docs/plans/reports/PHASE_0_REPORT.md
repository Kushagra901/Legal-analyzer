# Phase 0 Report — Stabilize & Baseline (`phase-0-stabilize`)

**Date:** 2026-12-03  
**Stage:** `S1` (Implementation Plan v1.1 Phase 0)  
**Branch:** `phase-0-stabilize` (branched from local baseline tag `v1-baseline` @ `71ee9c1`)  
**Status:** Complete — awaiting owner `"approved S1"` sign-off before starting Phase 1 (`phase-1-explanations`).  

---

## 1. Commits on `phase-0-stabilize`

1. `f29ca4a` — `docs(plans): record Implementation Plan v1.1 and S0 verification`
2. `f40d310` — `phase-0 task 0.1: fix frontend/backend contract mismatches`
3. `290ade5` — `phase-0 task 0.2: fix AnalyticsETLService and DataQualityService against real ORM schema`
4. `14dc8c0` — `phase-0 task 0.4: return clean 400 for malformed chat conversation_id`
5. `ee54a2e` — `phase-0 task 0.6: return 501 for /ocr stub and 400 when text is missing`
6. `3b92106` — `phase-0 task 0.5: remove chat emoji, display confidence, and surface errors`
7. `0107ccd` — `phase-0 task 0.7: remove duplicate admin header and hardcoded role text`
8. `3eb8cd3` — `phase-0 task 0.8: add ci lint check and pytest slow/postgres markers`
9. `363ddca` — `phase-0 task 0.9: align DESIGN.md, label experimental analytics, deprecate legacy SQL`
10. `9158b2f` — `phase-0 task 0.3: single primary dispatch with N8N_ENABLED flag and idempotent worker`
11. `b54feb2` — `phase-0 task 0.8: mark 4 slowest test modules with slow marker`
12. `4b983f1` — `phase-0 task 0.10: capture baseline CUAD 30-contract benchmark and BASELINE.md`
13. *(Final report commit)* — `phase-0: add PHASE_0_REPORT.md and update PROGRESS.md`

---

## 2. Files Created and Modified (`v1-baseline` -> `phase-0-stabilize`)

### Backend Code, Config & Workflows (Touch-Point Register)
- **Modified** [schemas.py](file:///d:/legal/backend/app/models/schemas.py) (`0.1`): Added optional `safety_score` and `risk_level` fields to `DocumentListItemResponse`.
- **Modified** [crud.py](file:///d:/legal/backend/app/api/v1/routers/documents/crud.py) (`0.1`, `0.3`): Populated `safety_score` and `risk_level` in `list_documents`; gated `trigger_n8n_webhook` behind `settings.N8N_ENABLED`.
- **Modified** [analytics_etl_service.py](file:///d:/legal/backend/app/services/analytics_etl_service.py) (`0.2`): Fixed joins against real ORM schema (`users.org_id`, `risk_flags.severity`, `compliance_checks.result`, lowercase `LOWER(status) = 'completed'`, explicit UUIDs, SQLite/Postgres SQL compatibility).
- **Modified** [data_quality_service.py](file:///d:/legal/backend/app/services/data_quality_service.py) (`0.2`): Switched to timezone-aware UTC timestamps (`datetime.now(UTC)`), real `ExtractedText.content`, `Clause.clause_text`, and `RiskFlag.severity`.
- **Modified** [config.py](file:///d:/legal/backend/app/core/config.py) (`0.3`): Added `N8N_ENABLED: bool = False`.
- **Modified** [tasks.py](file:///d:/legal/backend/app/workers/tasks.py) (`0.3`): Added `AutomationRun` (`"Legal Analyzer Pipeline"`) running guard, `_clear_prior_analysis_rows` atomic cleanup inside the single completion transaction, failure rollback tracking on `AutomationRun`, and `compliance_service.detect_rule_set`.
- **Modified** [n8n_workflow.json](file:///d:/legal/n8n_workflow.json) (`0.3`): Updated email link path to `/documents/{{ $json.document_id }}` and replaced `Bearer re_placeholder_key` with `=Bearer {{ $env.RESEND_API_KEY }}`.
- **Modified** [chat.py](file:///d:/legal/backend/app/api/v1/routers/documents/chat.py) (`0.4`): Validated `body.conversation_id` UUID cleanly with HTTP `400`.
- **Modified** [analysis.py](file:///d:/legal/backend/app/api/v1/routers/documents/analysis.py) (`0.6`): Returned HTTP `501` on `POST /{document_id}/ocr` stub and HTTP `400` when `ExtractedText` is missing in `/analyze` and `/agent-analyze` (removed `"Sample contract text."` fallback).

### Frontend Code (Touch-Point Register)
- **Modified** [client.ts](file:///d:/legal/frontend/lib/api/client.ts) (`0.1`): Added optional `compliance_violations?: string[]` to `AnalysisDetailResponse`; removed unused `updateClause` method.
- **Modified** [documents/[id]/page.tsx](file:///d:/legal/frontend/app/(dashboard)/documents/%5Bid%5D/page.tsx) (`0.1`): Updated clause badge resolution (`c.severity || c.risk_level || "low"`) and normalized `compliance_violations` rendering.
- **Modified** [document-chat-drawer.tsx](file:///d:/legal/frontend/components/documents/document-chat-drawer.tsx) (`0.5`): Removed `📍` emoji from citation controls, rendered plain-text `Confidence: {msg.confidence}`, and added visible `role="alert"` error state for load/send failures.
- **Modified** [admin/page.tsx](file:///d:/legal/frontend/app/(dashboard)/admin/page.tsx) (`0.7`): Removed duplicate `<header>` and inner `min-h-screen` shell inside dashboard layout.
- **Modified** [layout.tsx](file:///d:/legal/frontend/app/(dashboard)/layout.tsx) (`0.7`): Replaced hardcoded `"Licensed User Mode"` label with dynamic Supabase session role display (`Role: {userRole}`).

### Tests Added & Updated
- **Created** [test_api_contract_fields.py](file:///d:/legal/backend/tests/test_api_contract_fields.py) (`0.1`): Verifies list `safety_score`/`risk_level` and detail clause `severity` + `compliance_violations`.
- **Modified** [test_analytics_etl.py](file:///d:/legal/backend/tests/test_analytics_etl.py) & [test_data_quality.py](file:///d:/legal/backend/tests/test_data_quality.py) (`0.2`): Replaced inline mock-only service classes with `4` SQLite ORM integration tests running the real `AnalyticsETLService` and `DataQualityService`.
- **Created** [test_chat_conversation_id_validation.py](file:///d:/legal/backend/tests/test_chat_conversation_id_validation.py) (`0.4`): Asserts malformed `conversation_id` returns HTTP `400`.
- **Created** [test_analysis_stubs_removed.py](file:///d:/legal/backend/tests/test_analysis_stubs_removed.py) (`0.6`): Asserts `/ocr` returns `501` and missing extracted text returns `400`.
- **Created** [test_n8n_dispatch_flag.py](file:///d:/legal/backend/tests/test_n8n_dispatch_flag.py) (`0.3`): Verifies `N8N_ENABLED` defaults `False`, skips webhook when `False`, dispatches when `True`, and checks `n8n_workflow.json` path/secret env syntax.
- **Created** [test_analysis_idempotency.py](file:///d:/legal/backend/tests/test_analysis_idempotency.py) (`0.3`): Verifies rerun cleanup without duplication, auto-detected ruleset, concurrent `running` skip, and rollback preservation on error.
- **Modified (Owner-Approved Touch-Point Addition)** [test_upload.py](file:///d:/legal/backend/tests/test_upload.py) (`0.3` + `0.8`): Minimally enabled `settings.N8N_ENABLED = True` inside `test_upload_valid_pdf` and `test_upload_valid_docx` (preserving existing `mock_webhook` assertions) and added module-level `pytestmark = pytest.mark.slow`.
- **Modified (Owner-Approved Slow Test Markers, Zero Logic Changes)** (`0.8`): Added module-level `pytestmark = pytest.mark.slow` to the `4` slowest backend test files identified by `pytest --durations=20`:
  - [test_api_rate_limiting.py](file:///d:/legal/backend/tests/test_api_rate_limiting.py) (top calls: `17.44s`, `16.67s`, `10.03s`)
  - [test_evaluate_contracts.py](file:///d:/legal/backend/tests/test_evaluate_contracts.py) (top call: `13.57s`)
  - [test_upload.py](file:///d:/legal/backend/tests/test_upload.py) (top calls: `6.61s`, `5.84s`)
  - [test_document_process_pipeline.py](file:///d:/legal/backend/tests/test_document_process_pipeline.py) (top calls: `5.52s`, `5.29s`)
- **Created** [contract-alignment.test.tsx](file:///d:/legal/frontend/components/documents/__tests__/contract-alignment.test.tsx) (`0.1`): Vitest regression test for `clause.severity` badge and `compliance_violations`.
- **Created** [document-chat-drawer.test.tsx](file:///d:/legal/frontend/components/documents/__tests__/document-chat-drawer.test.tsx) (`0.5`): Vitest test verifying zero emoji citations, plain-text confidence rendering, and alert error display.

### CI, Docs & Baseline Artifacts
- **Modified** [.github/workflows/ci.yml](file:///d:/legal/.github/workflows/ci.yml) (`0.8`): Added `-m "not slow and not postgres"` fast CI pytest filter, added `npm run lint`, and documented why Playwright stays out of CI.
- **Modified** [backend/pyproject.toml](file:///d:/legal/backend/pyproject.toml) (`0.8`): Registered `slow` and `postgres` pytest markers.
- **Modified** [DESIGN.md](file:///d:/legal/DESIGN.md) (`0.9`): Aligned color/font tokens with live [globals.css](file:///d:/legal/frontend/app/globals.css) and [layout.tsx](file:///d:/legal/frontend/app/layout.tsx) (`#f9f6f0`, `#1c1c1c`, `#0d1b2a`, `#0a1420`, `--highlight-clause: #f5e6b8`, `Newsreader`, `IBM Plex Sans`).
- **Created** [backend/migrations/README_DEPRECATED.md](file:///d:/legal/backend/migrations/README_DEPRECATED.md) (`0.9`): Marks `migrate.py` and `0001..0011.sql` deprecated without deleting them; Alembic documented as sole migration path.
- **Modified** [README.md](file:///d:/legal/README.md) (`0.9`): Labeled PySpark, Kafka, Databricks/Delta Lake, Star Schema/Window Views, ADF, and Airflow modules as `"experimental, not part of the core product"`.
- **Created (`backend/evals/reports/baseline/`)** (`0.10`): [BASELINE.md](file:///d:/legal/backend/evals/reports/baseline/BASELINE.md), [cuad_real_30_phase0_rerun.json](file:///d:/legal/backend/evals/reports/baseline/cuad_real_30_phase0_rerun.json), plus read-only copies of [cuad_real_30_benchmark.json](file:///d:/legal/backend/evals/reports/baseline/cuad_real_30_benchmark.json), [benchmark_results.json](file:///d:/legal/backend/evals/reports/baseline/benchmark_results.json), and [benchmark_after_fixes.json](file:///d:/legal/backend/evals/reports/baseline/benchmark_after_fixes.json).
- **Created / Updated (`docs/plans/`)**: [LEGAL_ANALYZER_IMPLEMENTATION_PLAN_v1.1.md](file:///d:/legal/docs/plans/LEGAL_ANALYZER_IMPLEMENTATION_PLAN_v1.1.md), [S0_VERIFICATION_REPORT.md](file:///d:/legal/docs/plans/S0_VERIFICATION_REPORT.md), [PROGRESS.md](file:///d:/legal/docs/plans/PROGRESS.md), and [PHASE_0_REPORT.md](file:///d:/legal/docs/plans/reports/PHASE_0_REPORT.md).

---

## 3. Schema & Endpoint Summary

- **Alembic revisions added:** `None` (head remains `b2c3d4e5f6a7`; no Alembic command executed against remote Supabase).
- **New API endpoints added:** `None`.
- **Behavior changes on existing endpoints:**
  - `GET /api/v1/documents`: Now populates optional `safety_score` and `risk_level` on list items.
  - `POST /api/v1/documents`: Skips `trigger_n8n_webhook` unless `N8N_ENABLED=True` (default `False`).
  - `POST /api/v1/documents/{document_id}/chat`: Returns HTTP `400` on invalid `conversation_id` UUID.
  - `POST /api/v1/documents/{document_id}/ocr`: Stub returns HTTP `501`.
  - `POST /api/v1/documents/{document_id}/analyze` & `/agent-analyze`: Return HTTP `400` when `ExtractedText` is missing/blank.

---

## 4. Verification Results & Measured Metrics

| Check / Metric | Command Used | Phase 0 Result | S0 Baseline |
|---|---|---|---|
| **Backend Ruff Lint** | `.\.venv\Scripts\ruff.exe check .` | **Passed (`0` errors)** | Passed (`0` errors) |
| **Backend Full Suite** | `.\.venv\Scripts\pytest.exe --cov=app --cov-report=term-missing --tb=short -q` | **288 passed, 0 failed** (`138.87 s`, `83%` cov: `4996` stmts, `860` miss) | 286 passed (`448.03 s`, `82%` cov) |
| **Backend Fast CI Suite** | `.\.venv\Scripts\pytest.exe -m "not slow and not postgres" --cov=app --cov-report=term-missing --cov-fail-under=75 -q` | **257 passed, 31 deselected, 0 failed** (`48.52 s`, `78.62%` cov) | — |
| **New / Replaced Backend Tests** | Phase 0 test files | **10** new tests across 5 new files; **4** real SQLite integration tests across 2 mock-replaced files (`test_analytics_etl.py`, `test_data_quality.py`) | Inline mocks in `test_analytics_etl.py` & `test_data_quality.py` |
| **Frontend Typecheck** | `npx tsc --noEmit` | **Passed (`0` errors)** | — |
| **Frontend Lint** | `npm run lint` | **Passed (`0` errors, `0` warnings)** | Passed (`0` errors) |
| **Frontend Unit Tests** | `npm test` (`vitest run`) | **8 files, 21 passed, 0 failed** (`20.82 s`, `3` new tests) | 6 files, 18 passed (`22.10 s`) |
| **Frontend Production Build** | `npm run build` | **not verified in agent environment** (proxy/offline Google Fonts restriction; owner to run locally) | Failed in S0 proxy environment |
| **CUAD Real-30 (`seed=42`)** | `.\.venv\Scripts\python.exe -m scripts.evaluate_contracts --cuad-path ./data/CUAD_v1.json --num-contracts 30 --seed 42 --output-json ./evals/reports/baseline/cuad_real_30_phase0_rerun.json` | **Tier 2 (`gemini-3.1-flash-lite`, `30/30` OK):** Macro P `0.6387` / R `0.5234` / F1 `0.5444`; Micro P `0.8299` / R `0.5801` / F1 `0.6829`; `30/41` non-zero categories; `224.47 s` | Saved `cuad_real_30_benchmark.json`: Macro F1 `0.5354`; Micro P `0.8357` / R `0.5801` / F1 `0.6848`; `31/41` non-zero categories; `903.16 s` |
| **P0 / P1 Defects Closed** | Plan Section 1.3 vs Phase 0 commits | **14** (`6` P0 items across Tasks 0.1–0.2; `8` P1 items across Tasks 0.3–0.6) | 0 |

---

## 5. Known Limitations & Next Gate

- **`npm run build` verification:** **not verified in agent environment** (`next/font/google` in [layout.tsx](file:///d:/legal/frontend/app/layout.tsx) requires outbound Google Fonts access blocked by this environment's proxy); owner will run `cd frontend && npm run build` locally.
- **Internal UUID fallback note:** `"Sample contract text."` was removed from [analysis.py](file:///d:/legal/backend/app/api/v1/routers/documents/analysis.py), but still exists in internal UUID-based helpers inside `llm_service.py` (L725) and `compliance_service.py` (L91) (noted out of Phase 0 scope in S0).
- **Local Postgres testing:** Phase 0 added no schema migrations and all analytics ETL / data quality integration tests ran against SQLite `:memory:`; Phase 1 (`Alembic` revision + RLS checks) should target local development Postgres as well as SQLite.
- **Next Action Required:** Reply `"approved S1"` to start **S2 (Phase 1)** on branch `phase-1-explanations`.
