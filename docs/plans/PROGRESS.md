# Legal Analyzer v1.1 Progress

Plan: docs/plans/LEGAL_ANALYZER_IMPLEMENTATION_PLAN_v1.1.md (copied to docs/plans/ from root)
Last updated: 2026-12-03   Agent session: S1

## Stage status
| Stage | Branch | Status (not started / in progress / done) | Owner approval (yes/no) | Report file |
|---|---|---|---|---|
| S0 verification | n/a (verified on fix/pre-deployment-security-and-ops-hardening @ 71ee9c1) | done | yes | S0_VERIFICATION_REPORT.md |
| S1 Phase 0 | phase-0-stabilize | done (awaiting owner review) | | reports/PHASE_0_REPORT.md |
| S2 Phase 1 | phase-1-explanations | not started | | reports/PHASE_1_REPORT.md |
| S3 Phase 2 | phase-2-retrieval-evals | not started | | reports/PHASE_2_REPORT.md |
| S4 Phase 3 | phase-3-verification | not started | | reports/PHASE_3_REPORT.md |

## Task log
| Task ID | Description | Status | Commit | Tests run (pass/fail) | Notes |
|---|---|---|---|---|---|
| S0 | Verify all 13 Section 3 assumptions, Touch-Point Register, git baseline, and run existing test suites (no code edits) | done | f29ca4a | Backend: ruff pass (0 errors), pytest 286 passed / 0 failed (448.03s, 82% cov); Frontend: lint pass (0 errors), vitest 18/18 passed (22.10s), next build failed in offline/proxy Google Fonts fetch | Tagged `v1-baseline` on `71ee9c1`; branched `phase-0-stabilize`; see S0_VERIFICATION_REPORT.md |
| 0.1 | Fix frontend/backend contract mismatches and add regression tests | done | f40d310 | Backend `test_api_contract_fields.py` + `test_pagination.py`: 7 passed; Frontend `contract-alignment.test.tsx`: 1 passed | Added `safety_score`/`risk_level` on list items, aligned `severity` & `compliance_violations`, removed unused `updateClause` |
| 0.2 | Fix `AnalyticsETLService` and `DataQualityService` against real ORM schema; replace mock-only tests | done | 290ade5 | Backend `test_analytics_etl.py` + `test_data_quality.py` + `test_backend_coverage_boost.py`: 18 passed | Replaced inline mock classes with 4 real SQLite ORM integration tests |
| 0.3 | Gate n8n webhook (`N8N_ENABLED=False`), add `AutomationRun` guard + atomic rerun cleanup + detected ruleset, fix `n8n_workflow.json` link/env | done | 9158b2f | Backend targeted 7 files (after `test_upload.py` fix): 30 passed; full suite: 288 passed | Approved touch-point addition: enabled `N8N_ENABLED=True` inside `test_upload.py` L135 & L193 tests only |
| 0.4 | Return HTTP 400 on malformed `conversation_id` in chat router | done | 14dc8c0 | Backend `test_chat_conversation_id_validation.py` + `test_document_chat.py`: 7 passed | Prevents unhandled UUID parse ValueError |
| 0.5 | Remove chat emoji, render confidence as plain text, surface send/load errors in UI | done | 3b92106 | Frontend `document-chat-drawer.test.tsx`: 2 passed | Verified ESLint clean and visible `role="alert"` |
| 0.6 | Return 501 for `/ocr` stub and 400 when extracted text is missing | done | ee54a2e | Backend `test_analysis_stubs_removed.py` + `test_agent_analyze.py` + `test_sanitized_exceptions.py`: 13 passed | Removed `"Sample contract text."` fallback from `analysis.py` |
| 0.7 | Remove duplicate `<header>` in admin page and hardcoded role string in dashboard layout | done | 0107ccd | Frontend `tsc --noEmit`, `eslint`, `vitest`: 8 files / 21 passed | Dynamic session role display when authenticated |
| 0.8 | Add `npm run lint` to CI, register `slow`/`postgres` pytest markers, annotate 4 slowest test files | done | 3eb8cd3, b54feb2 | Backend fast CI selection (`-m "not slow and not postgres"`): 257 passed, 31 deselected, 48.52s, 78.62% cov | Annotated `test_api_rate_limiting.py`, `test_evaluate_contracts.py`, `test_upload.py`, `test_document_process_pipeline.py` with `pytestmark = pytest.mark.slow` (approved) |
| 0.9 | Align `DESIGN.md`, deprecate legacy SQL migrations (`README_DEPRECATED.md`), label experimental modules in `README.md` | done | 363ddca | Verified all 11 legacy SQL files + `migrate.py` intact | Updated `DESIGN.md` tokens to match `globals.css`/`layout.tsx` |
| 0.10 | Capture Phase 0 baseline artifacts and live 30-contract CUAD re-run (`seed=42`) | done | 4b983f1 | Live CUAD 30 contracts (`gemini-3.1-flash-lite`, `224.47s`): Macro F1 `0.5444`, Micro F1 `0.6829`; full suite: 288 passed (`138.87s`, `83%` cov) | Saved comparison and SW baseline in `backend/evals/reports/baseline/BASELINE.md` |

## Metrics ledger (measured values only)
| Metric | How measured | Baseline | After | Phase |
|---|---|---|---|---|
| Backend tests (count, runtime) | `.\.venv\Scripts\python.exe -m pytest --cov=app --cov-report=term-missing --tb=short -q` | 286 passed, 448.03 s (44 `test_*.py` files) | 288 passed, 138.87 s (fast CI `-m "not slow and not postgres"`: 257 passed in 48.52 s) | 0 to 3 |
| Backend line coverage | `pytest --cov=app` | 82% (4,903 stmts, 861 miss) | 83% (4,996 stmts, 860 miss; fast CI: 78.62%) | 0 to 3 |
| Frontend tests & lint | `npx tsc --noEmit && npm run lint && npm test` | 18 passed (6 files), lint clean; `npm run build` failed in offline proxy | 21 passed (8 files, 20.82 s), `tsc` + `eslint` clean; `npm run build` not verified in agent environment | 0 to 3 |
| CUAD micro P / R / F1 (30 contracts, seed 42) | `scripts/evaluate_contracts.py --cuad-path ./data/CUAD_v1.json --num-contracts 30 --seed 42` | 0.8357 / 0.5801 / 0.6848 (`cuad_real_30_benchmark.json`) | 0.8299 / 0.5801 / 0.6829 (Tier 2 `gemini-3.1-flash-lite`, `cuad_real_30_phase0_rerun.json`) | 0, 2 (optional) |
| CUAD macro F1, non-zero categories | `cuad_real_30_benchmark.json` vs `cuad_real_30_phase0_rerun.json` | 0.5354, 31 of 41 | 0.5444, 30 of 41 | 0, 2 (optional) |
| CUAD held-out micro F1 (different seed) | `evaluate_contracts.py` | | | 2 (optional) |
| P0 and P1 defects closed | Phase 0 report (`PHASE_0_REPORT.md`) | 0 | 14 (6 P0 + 8 P1 items across Tasks 0.1–0.6) | 0 |
| Mock-only tests replaced by real tests | Phase 0 report (`PHASE_0_REPORT.md`) | 0 | 2 files (`test_analytics_etl.py`, `test_data_quality.py` -> 4 SQLite integration tests) | 0 |
| Explanation sentences linked to source (%) | Phase 1 eval | | | 1 |
| Sentences verified / needs review / unverified (%) | statuses | | | 1 |
| L1 fault detection rate (%) and false positives | `explain_faults.jsonl` | | | 1 |
| Explanation latency p50 / p95 (s), by tier | `llm_call_logs` | | | 1 |
| Recall@5, MRR, nDCG@10: dense baseline | `run_retrieval_eval.py` | | | 2 |
| Recall@5, MRR, nDCG@10: best mode | `run_retrieval_eval.py` | | | 2 |
| Abstention AUROC | `run_retrieval_eval.py` | | | 2 |
| Retrieval p95 latency per mode (ms) | `run_retrieval_eval.py` | | | 2 |
| Long-doc results (50 and 100 pages) | `run_long_doc_benchmark.py` | | | 2 |
| LLM fallback rate (%), avg est. cost per document | `llm_call_logs` | | | 2 |
| Citation-fault detection and false-positive rate (%) | `run_citation_eval.py` | | | 3 |
| Mean reading grade, source to explained | `readability_service` | | | 3 |
| Study accuracy and time (optional) | `analyze_study.py` | | | 3 |

## Plan edits proposed or approved
- Approved (owner approved S0 and recommended plan adjustments on 2026-12-02):
  1. Remove false assumption that `document_chunks` already keeps offsets (`database_models.py` L307-324, `embedding_service.py` L80-L126); add nullable chunk offsets or compute runtime offsets from `extracted_text.content`.
  2. Correct Phase 1 source-highlighting target from `clause-highlight.tsx` (Touch-Point F3, which renders Pane 2 clause cards) to `documents/[id]/page.tsx` Pane 1 (`F1`, L476-506).
  3. Wrap the 3 internal transport helpers inside `llm_service.py` (`_call_claude`, `_call_gemini`, `_execute_ollama_request`) behind one central helper inside Touch-Point B9.
  4. Add `backend/requirements.txt` (`B16`) to Touch-Point Register (`Section 2.3`) for Section 12 dependencies (`rapidfuzz`, `rank_bm25`, `textstat`, `PyYAML`).
  5. Update Appendix C.4 `ChatCitationResponse` shape to keep `"clause_type"` alongside optional `"chunk_id"`, `"verdict"`, `"support_score"`.
  6. Update Section 7.2 B document name from `safe-agreement-real.docx` to `safe-agreement-real.docx.docx`, and Section 7.2 A sampling note (`load_cuad_dataset` importable, `random.seed(42)` sampling replicated since inline in `run_evaluation`).
  7. Update Section 1.2 baseline numbers to verified S0 measurement (`fix/pre-deployment-security-and-ops-hardening @ 71ee9c1`, 286 passed in 448.03 s, 82% cov, 44 `test_*.py` files) and note `"Sample contract text."` also appears in `llm_service.py` L725 and `compliance_service.py` L91.
- Approved S1 Touch-Point Register additions (owner approved on 2026-12-03):
  8. Add `backend/tests/test_upload.py` for Task 0.3 minimal `settings.N8N_ENABLED = True` patches inside `test_upload_valid_pdf` and `test_upload_valid_docx` (keeping existing webhook assertions).
  9. Add `backend/tests/test_api_rate_limiting.py`, `backend/tests/test_evaluate_contracts.py`, `backend/tests/test_upload.py`, and `backend/tests/test_document_process_pipeline.py` for Task 0.8 module-level `pytestmark = pytest.mark.slow` annotations (zero logic changes).

## Open questions for the owner
- S1 (Phase 0) complete on `phase-0-stabilize`; awaiting owner `"approved S1"` sign-off before starting S2 (`phase-1-explanations`) and local owner execution of `cd frontend && npm run build`.

## Discovered issues (out of scope)
- Frontend `npm run build`: **not verified in agent environment** (`next/font/google` could not fetch `IBM Plex Sans` and `Newsreader` from `https://fonts.googleapis.com` in this proxy/offline environment during S0; owner will run locally).
- `b2c3d4e5f6a7_analytics_star_schema_views_and_rls.py` `downgrade()` (`lines 328-339`) drops Postgres views and `documents.storage_path` only (does not drop the 7 analytics tables created if missing during `upgrade()`).
- `"Sample contract text."` placeholder fallback also exists in `llm_service.py` (L725) and `compliance_service.py` (L91) in addition to `analysis.py` (L191, L297).
