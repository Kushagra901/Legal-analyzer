# Phase 3 Report — Citation Verification, Readability, User Study & Packaging (`phase-3-verification`)

**Date:** 2026-12-09  
**Stage:** `S4` (Implementation Plan v1.1 Phase 3, Tasks `3.1`, `3.2`, `3.3`, `3.6`, `3.7`, `3.8`, `3.9`; optional `3.4` and `3.5` skipped per owner directive; **no `v1.1` tag created**)  
**Branch:** `phase-3-verification` (branched from `phase-2-retrieval-evals` @ `7354be5`)  
**Default Flags:** `RETRIEVAL_MODE="dense"`, `CITATION_VERIFY_ENABLED=False`

---

## 1. Files Created and Modified (`phase-2-retrieval-evals` -> `phase-3-verification`)

### Backend Code, Config & Migration (`e5f6a7b8c9d0`)
- **Modified** [requirements.txt](file:///d:/legal/backend/requirements.txt) (`3.3`, Touch-Point `B16`): Pinned `textstat==0.7.13` (installed in `backend/.venv` alongside `pyphen==0.19.0`).
- **Modified** [config.py](file:///d:/legal/backend/app/core/config.py) (`3.1`, Touch-Point `B3`): Appended `CITATION_VERIFY_ENABLED: bool = False`.
- **Modified** [database_models.py](file:///d:/legal/backend/app/models/database_models.py) (`3.1`, Touch-Point `B1`): Added nullable `ChatMessage.grounding_score` (`Float`).
- **Created** [e5f6a7b8c9d0_add_chat_grounding_score.py](file:///d:/legal/backend/alembic/versions/e5f6a7b8c9d0_add_chat_grounding_score.py) (`3.1`): Chains strictly from `d4e5f6a7b8c9` (`down_revision = "d4e5f6a7b8c9"`), adding nullable `chat_messages.grounding_score` cleanly with offline-SQL support and reversible `downgrade()`. Confirmed `chat_messages.citations` is `JSON` in both ORM and baseline schema (`8d25bf777106`).
- **Modified** [schemas.py](file:///d:/legal/backend/app/models/schemas.py) (`3.1`, `3.3`, Touch-Point `B2`): Added optional `chunk_id`, `verdict`, `support_score`, `dropped` on `ChatCitationResponse`, optional `grounding_score` on `ChatResponse` / `ChatHistoryItemResponse`, and `DocumentReadabilityResponse` schemas (`DocumentReadabilitySummaryResponse`, `ClauseReadabilityItemResponse`).
- **Created** [citation_verifier_service.py](file:///d:/legal/backend/app/services/citation_verifier_service.py) (`3.1`): Claim sentence splitter (skipping hedges/disclaimers), citation-to-chunk resolver, lexical overlap + L1 fact/modal/negation/party verifier, distinct-tier L2 entailment judge (`Appendix D.3` shape), `dropped=True` retention in stored JSON while pruning `unsupported` citations from responses, and abstention fallback returning `ChatService`'s exact string (`"I can't find that in this document"`) when zero claims retain a `verified` citation.
- **Modified** [chat_service.py](file:///d:/legal/backend/app/services/chat_service.py) (`3.1`, Touch-Point `B8`): Added `verify_answer_citations(...)` gated behind `CITATION_VERIFY_ENABLED`.
- **Modified** [chat.py](file:///d:/legal/backend/app/api/v1/routers/documents/chat.py) (`3.1`, Touch-Point `B6`): Preserves identical flag-off responses (`grounding_score=None`), persists `_stored_citations` (with `dropped=True`) + `grounding_score` when enabled, and excludes `dropped=True` entries from live chat & history responses.
- **Created** [readability_service.py](file:///d:/legal/backend/app/services/readability_service.py) (`3.3`): Computes Flesch-Kincaid grade, Flesch reading ease, and average sentence length using `textstat` when local `nltk` `cmudict` exists and falling back cleanly offline via `pyphen` (`en_US`) without runtime network fetches; restricted to English (`"en"`).
- **Modified** [simplification_service.py](file:///d:/legal/backend/app/services/simplification_service.py) (`3.3`): Computes and stores `reading_grade_source` and `reading_grade_explained` on `ClauseExplanation` when explaining clauses.
- **Modified** [comprehension.py](file:///d:/legal/backend/app/api/v1/routers/documents/comprehension.py) (`3.3`): Added `GET /api/v1/documents/{document_id}/readability` (`@limiter.limit("60/minute")`, tenant-isolated).
- **Modified** [admin_metrics.py](file:///d:/legal/backend/app/api/v1/routers/admin_metrics.py) (`3.6`): Added `GET /api/v1/admin/explanation-feedback-summary` (`total`, `helpful`, `not_helpful`, admin-only RBAC, `@limiter.limit("30/minute")`).

### Frontend (`3.2`, `3.3`)
- **Modified** [types-comprehension.ts](file:///d:/legal/frontend/lib/api/types-comprehension.ts) & [client.ts](file:///d:/legal/frontend/lib/api/client.ts) (`F4`): Added `DocumentReadabilityResponse`, `getDocumentReadability`, and optional verification fields (`chunk_id`, `verdict`, `support_score`, `dropped`, `grounding_score`).
- **Modified** [document-chat-drawer.tsx](file:///d:/legal/frontend/components/documents/document-chat-drawer.tsx) (`3.2`, Touch-Point `F2`): Added `Verified` / `Partial support` labels per citation (leaving flag-off buttons untouched), click-to-highlight, plain-text `"Grounding: X of Y claims supported"`, and calm abstention notice when `grounding_score == 0`.
- **Modified** [plain-english-panel.tsx](file:///d:/legal/frontend/components/documents/plain-english-panel.tsx) (`3.3`): Displays `Reading grade X to Y (approximate automated formulas; English only)` when reading grades are present.
- **Updated** [document-chat-drawer.test.tsx](file:///d:/legal/frontend/components/documents/__tests__/document-chat-drawer.test.tsx) & [plain-english-panel.test.tsx](file:///d:/legal/frontend/components/documents/__tests__/plain-english-panel.test.tsx).

### Evaluation Suites, User Study & Docs (`3.6`, `3.7`, `3.8`, `3.9`)
- **Created** [citation_faults.jsonl](file:///d:/legal/backend/evals/datasets/citation_faults.jsonl) (`26`-case **development set**: `16` faults across `wrong_number`, `wrong_party`, `unrelated_chunk`, `negation_flip` + `10` valid controls), [run_citation_eval.py](file:///d:/legal/backend/evals/run_citation_eval.py) (`--file` + `--live`), [run_faithfulness_eval.py](file:///d:/legal/backend/evals/run_faithfulness_eval.py) (`--live`), [run_readability_eval.py](file:///d:/legal/backend/evals/run_readability_eval.py), and report outputs (`citation_eval.json`, `faithfulness_eval.json`, `readability_eval.json`).
- **Created** `docs/user_study/` ([protocol.md](file:///d:/legal/docs/user_study/protocol.md), [consent.md](file:///d:/legal/docs/user_study/consent.md), [passages.md](file:///d:/legal/docs/user_study/passages.md), [results_template.csv](file:///d:/legal/docs/user_study/results_template.csv), [analyze_study.py](file:///d:/legal/docs/user_study/analyze_study.py)).
- **Created** [comprehension-layer.md](file:///d:/legal/docs/architecture/comprehension-layer.md) (including `"Deployment order and rollback"`), [demo-script.md](file:///d:/legal/docs/architecture/demo-script.md), and **Modified** [README.md](file:///d:/legal/README.md) (`R4`).
- **Created Tests:** [test_citation_verifier.py](file:///d:/legal/backend/tests/test_citation_verifier.py), [test_readability_service.py](file:///d:/legal/backend/tests/test_readability_service.py), [test_verification_migration.py](file:///d:/legal/backend/tests/test_verification_migration.py), [test_citation_eval_cli.py](file:///d:/legal/backend/tests/test_citation_eval_cli.py); extended [test_comprehension_isolation.py](file:///d:/legal/backend/tests/test_comprehension_isolation.py).

---

## 2. Migration Verification & Exact Postgres SQL (for Manual Inspection)

1. **SQLite round-trip verified (`test_verification_migration.py`):**
   - `alembic upgrade d4e5f6a7b8c9` -> `alembic upgrade head` (`e5f6a7b8c9d0`) -> verified nullable `chat_messages.grounding_score` -> `alembic downgrade d4e5f6a7b8c9` -> verified `grounding_score` removed while `citations` preserved -> re-`alembic upgrade head`.
2. **Exact PostgreSQL DDL (`alembic upgrade d4e5f6a7b8c9:e5f6a7b8c9d0 --sql`):**
```sql
BEGIN;

ALTER TABLE chat_messages ADD COLUMN grounding_score FLOAT;

UPDATE alembic_version SET version_num='e5f6a7b8c9d0' WHERE alembic_version.version_num = 'd4e5f6a7b8c9';

COMMIT;
```
3. **Exact PostgreSQL Rollback DDL (`alembic downgrade e5f6a7b8c9d0:d4e5f6a7b8c9 --sql`):**
```sql
BEGIN;

ALTER TABLE chat_messages DROP COLUMN grounding_score;

UPDATE alembic_version SET version_num='d4e5f6a7b8c9' WHERE alembic_version.version_num = 'e5f6a7b8c9d0';

COMMIT;
```
> **Deployment rule (`docs/architecture/comprehension-layer.md`):** Back up Supabase/Postgres first, run `alembic upgrade head` **before** rolling out updated application containers (because the ORM maps `clauses` offsets and `chat_messages.grounding_score`), and only downgrade migrations *after* rolling back app code.

---

## 3. Measured Phase 3 Verification & Evaluation Results

| Check / Eval | Command | Measured Result | Caveats |
|---|---|---|---|
| **Backend Ruff Lint** | `.\.venv\Scripts\ruff.exe check . ../docs/user_study/analyze_study.py` | **Passed (`0` errors)** | Static check across backend + study analyzer |
| **Backend Fast CI Suite** | `.\.venv\Scripts\pytest.exe -m "not slow and not postgres" --cov=app --cov-fail-under=75 -q` | **309 passed, 31 deselected, 0 failed** (`107.27 s`, **80.96%** cov across `7,057` stmts) | Matches CI `-m "not slow and not postgres"` |
| **Backend Full Suite** | `.\.venv\Scripts\pytest.exe --cov=app --cov-report=term-missing --tb=short -q` | **340 passed, 0 failed** (`174.19 s`, **84%** cov across `7,057` stmts) | All 340 tests passed with offline/mocked LLMs where external APIs aren't invoked |
| **Frontend Checks** | `npx tsc --noEmit && npm run lint && npm test` | **Passed:** `tsc` (`0` err), `eslint` (`0` err), **Vitest `12` files / `29` passed** (`17.44 s`) | `npm run build` **not verified in agent environment** (offline Google Fonts fetch) |
| **Citation Fault Eval** (`evals/reports/citation_eval.json`) | `.\.venv\Scripts\python.exe evals/run_citation_eval.py` | **`16/16` (`100.0%`) faults caught, `0/10` (`0.0%`) FP** (`n=26` cases) | **L1 only** (`citation_faults.jsonl` is a **development set**; run `--file <heldout.jsonl> --live` when a live L2 tier is available) |
| **Faithfulness Fault Eval** (`evals/reports/faithfulness_eval.json`) | `.\.venv\Scripts\python.exe evals/run_faithfulness_eval.py` | **L1 only: `12/12` (`100.0%`) caught, `0/8` (`0.0%`) FP** (`n=20` cases) | **L1 only** (`explain_faults.jsonl` is a **development set**; L2 judge `skipped_no_live_judge`, requires local Ollama or Claude alongside Gemini) |
| **Sample Contract Readability** (`evals/reports/readability_eval.json`) | `.\.venv\Scripts\python.exe evals/run_readability_eval.py` | Mean Flesch-Kincaid grade **`13.57 -> 7.67`** (`n=23` Gemini clauses across `6` docs) | Approximate English-only formulas (`textstat` / `pyphen`) across synthetic `test-documents/` |
| **User Study** (`docs/user_study/`) | `analyze_study.py --input results_template.csv` | `participants_n: 0` (`status: empty_dataset`) | Protocol, consent, passages & paired analyzer prepared; no human participants run yet |

---

## 4. Deviations & Deferred Items

- **Development Citation-Fault Set Size (`26` cases vs Plan's `40`):** Built `26` cases (`16` seeded faults + `10` controls) in `citation_faults.jsonl` per owner Rule `(b)` (*"~25 cases"*) alongside `--file <path>` support so you can evaluate your separate held-out file without risk of leakage.
- **L2 Judge Offline Constraint (`L1 only`):** No local Ollama model or Anthropic key is active in this environment; `--live` prerequisites and mocked L2 entailment tests are verified, while live `--live` runs must execute in an environment with a configured second tier.
- **Skipped Tasks `3.4` & `3.5`:** Skipped optional coverage extraction (`coverage_service.py` / `GET /coverage`) and optional MCP `get_clause_explanation` tool per owner scope directive.
- **No `v1.1` Tag Created:** Left untagged on `phase-3-verification` per Rule `(f)` for owner review.
