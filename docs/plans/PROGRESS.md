# Legal Analyzer v1.1 Progress

Plan: docs/plans/LEGAL_ANALYZER_IMPLEMENTATION_PLAN_v1.1.md (currently located at root: LEGAL_ANALYZER_IMPLEMENTATION_PLAN_v1.1.md)
Last updated: 2026-12-02   Agent session: S1

## Stage status
| Stage | Branch | Status (not started / in progress / done) | Owner approval (yes/no) | Report file |
|---|---|---|---|---|
| S0 verification | n/a (verified on fix/pre-deployment-security-and-ops-hardening @ 71ee9c1) | done | yes | S0_VERIFICATION_REPORT.md |
| S1 Phase 0 | phase-0-stabilize | in progress | | reports/PHASE_0_REPORT.md |
| S2 Phase 1 | phase-1-explanations | not started | | reports/PHASE_1_REPORT.md |
| S3 Phase 2 | phase-2-retrieval-evals | not started | | reports/PHASE_2_REPORT.md |
| S4 Phase 3 | phase-3-verification | not started | | reports/PHASE_3_REPORT.md |

## Task log
| Task ID | Description | Status | Commit | Tests run (pass/fail) | Notes |
|---|---|---|---|---|---|
| S0 | Verify all 13 Section 3 assumptions, Touch-Point Register, git baseline, and run existing test suites (no code edits) | done | n/a (verification only) | Backend: ruff pass (0 errors), pytest 286 passed / 0 failed (448.03s, 82% cov); Frontend: lint pass (0 errors), vitest 18/18 passed (22.10s), next build failed in offline/proxy Google Fonts fetch | See S0_VERIFICATION_REPORT.md for all plan-vs-code findings and owner questions |

## Metrics ledger (measured values only)
| Metric | How measured | Baseline | After | Phase |
|---|---|---|---|---|
| Backend tests (count, runtime) | `.\.venv\Scripts\python.exe -m pytest tests/ --cov=app --cov-report=term-missing --tb=short -q` | 286 passed, 448.03 s (44 `test_*.py` files) | | 0 to 3 |
| Backend line coverage | `pytest --cov=app` | 82% (4,903 stmts, 861 miss) | | 0 to 3 |
| CUAD micro P / R / F1 (30 contracts, seed 42) | `cuad_real_30_benchmark.json` (not yet re-run in S0; re-measure in Phase 0 per Plan Section 5.2) | 0.8357 / 0.5801 / 0.6848 (existing file reference) | | 0, 2 (optional) |
| CUAD macro F1, non-zero categories | `cuad_real_30_benchmark.json` (re-measure in Phase 0) | 0.5354, 31 of 41 (existing file reference) | | 0, 2 (optional) |
| CUAD held-out micro F1 (different seed) | `evaluate_contracts.py` | | | 2 (optional) |
| P0 and P1 defects closed | Phase 0 report | 0 | | 0 |
| Mock-only tests replaced by real tests | Phase 0 report | 0 | | 0 |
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

## Open questions for the owner
- All S0 setup questions resolved by owner approval using recommended defaults (`v1-baseline` on `71ee9c1`, `phase-0-stabilize` branch, `docs/plans/LEGAL_ANALYZER_IMPLEMENTATION_PLAN_v1.1.md`, local/test DB for S1-S4 dev checks).

## Discovered issues (out of scope)
- Frontend `npm run build` failed in this session because `next/font/google` could not fetch `IBM Plex Sans` and `Newsreader` from `https://fonts.googleapis.com` under lowercase `http_proxy`/`https_proxy` (`Error: next/font: error: Failed to fetch ... set HTTP_PROXY/HTTPS_PROXY`).
- `b2c3d4e5f6a7_analytics_star_schema_views_and_rls.py` `downgrade()` (`lines 328-339`) drops Postgres views and `documents.storage_path` only (does not drop the 7 analytics tables created if missing during `upgrade()`).
- `"Sample contract text."` placeholder fallback also exists in `llm_service.py` (L725) and `compliance_service.py` (L91) in addition to `analysis.py` (L191, L297).
