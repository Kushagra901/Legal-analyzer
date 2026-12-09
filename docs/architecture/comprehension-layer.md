# Comprehension & Verification Layer Architecture

## 1. System Overview & Architectural Scope
Legal Analyzer is structured into three tiers so the document review core stays testable without distributed infrastructure:
1. **Core FastAPI + Next.js Product:** Document upload, PDF/DOCX extraction + Tesseract fallback, clause analysis (`Claude -> Gemini -> Rules`), vector chunking (`pgvector`), Q&A chat, and comprehension/verification layer.
2. **Optional / Flagged Comprehension & Verification Extensions:** Plain-English clause explanations, character-offset span highlighting, guided-reading outline, English readability metrics, hybrid retrieval, LLM telemetry, and chat citation verification (`CITATION_VERIFY_ENABLED`).
3. **Experimental Analytics Layer (not part of the core product):** PySpark, Kafka, Delta Lake / Databricks, Star Schema views, ADF, and Airflow templates (`requirements-analytics.txt`).

> **Non-Legal-Advice Boundary:** Every explanation, readability summary, and chat answer assists document triage and **never replaces licensed legal counsel**. When faithfulness or citation verification cannot confirm a claim, the system falls back safely (gating `unverified` explanations behind original clause text; replacing ungrounded chat answers with `"I can't find that in this document"`).

```mermaid
flowchart LR
    Upload["Document Upload (PDF/DOCX)"] --> Extract["OCR / Text Extraction (extracted_text)"]
    Extract --> Analyze["Clause Extraction & Risk Flags (clauses)"]
    Analyze --> Simplify["SimplificationService (===BEGIN_DOC_=== delimiter + source_hash cache)"]
    Simplify --> Link["Span Linker (exact -> normalized -> rapidfuzz)"]
    Link --> Faith["FaithfulnessService: L1 Deterministic Floor -> Distinct-Tier L2 Judge -> Optional L3 NLI"]
    Simplify --> Read["ReadabilityService (Flesch-Kincaid, Reading Ease, ASL - EN only)"]

    Extract --> Chunk["Document Chunks + 768-dim pgvector + PG tsvector"]
    Chunk --> Retrieve["RetrievalService (dense default; bm25 / RRF hybrid / fail-open rerank behind RETRIEVAL_MODE)"]
    Retrieve --> ChatLLM["ChatService (Claude / Gemini / Rules)"]
    ChatLLM --> CiteVer["CitationVerifierService (CITATION_VERIFY_ENABLED)"]
    CiteVer --> Telemetry["LLM Telemetry (llm_call_logs Core insert)"]
```

---

## 2. Key Design Decisions & Caveats

1. **Separate `clause_explanations` + `explanation_feedback` tables (1:N normalized):** Avoids bloating `clauses` JSON payloads, enables language-scoped caching via SHA-256 `source_hash` (`clause_text + language + READING_GRADE_TARGET`), and preserves clarity ratings (`Clear`/`Unclear`) summarized by `GET /api/v1/admin/explanation-feedback-summary`.
2. **Nullable `clauses` offsets computed lazily (`start_char`, `end_char`, `offset_confidence`):** Populated on demand by `ensure_clause_offsets` (`exact -> normalized -> rapidfuzz >= 92`, or `unknown`), enabling Pane 1 highlights without breaking legacy clause rows that lack offsets.
3. **Deterministic L1 Floor + Distinct-Tier L2 Judge (never L1 bypass):**
   - `FaithfulnessService` runs `fact_extraction` (US & INR numbers/amounts, durations, ISO/text dates, modal strength, negation parity, critical-term omissions with `-0.05` penalty).
   - L2 judge strictly excludes `generator_tier` (`_available_tiers_excluding`) to prevent self-grading bias; when no second tier is reachable, `judge_tier = None` and `faithfulness_status` caps at `needs_review` (`Appendix E`).
4. **Retrieval Default (`RETRIEVAL_MODE = "dense"`):** Following Task 2.9 across `n=5` CUAD contracts (`205` total queries = `71` answerable + `134` unanswerable, cached embeddings), `A:hybrid` showed `Recall@5 Δ = +0.0446 [-0.0352, +0.1268]` (95% bootstrap CI crosses zero) even though added p95 latency (`+10.55 ms`) passed the amended `<= 50 ms` gate. Default remains `"dense"`, while `RetrievedChunk.abstention_score` retains dense top-chunk similarity across modes (AUROC `0.7841` vs `0.4509` RRF score).
5. **Central Non-Raising Telemetry (`llm_telemetry.py`):** Uses SQLAlchemy Core inserts inside `llm_call_logs` with a 60s unreachable-backend cooldown so logging errors never block user requests, storing token/latency/tier metadata and **never** raw document text or prompts.
6. **Flagged Chat Citation Verification (`CITATION_VERIFY_ENABLED = False` default):**
   - Splits draft answers into claims (skipping hedges and disclaimers).
   - Verifies each `(claim, citation, chunk)` pair with lexical support, L1 fact/modal/negation/directional-party checks, and distinct-tier L2 entailment judgment (`Appendix D.3`).
   - Marks `unsupported` citations with `dropped: true` inside persisted `chat_messages.citations` JSON while omitting them from API responses.
   - Falls back to ChatService's existing abstention string (`"I can't find that in this document"`) with `grounding_score = 0.0` when zero claims retain a `verified` citation.
7. **Approximate Readability (`readability_service.py`):** Uses `textstat` when local `nltk` `cmudict` is present and falls back cleanly to offline `pyphen` syllable counting + standard Flesch-Kincaid / Reading Ease formulas without network downloads. Restricted explicitly to English (`"en"`).
8. **Untrusted Input Boundary:** All document snippets and clauses pass through `_sanitize_input` and per-call random boundary delimiters (`===BEGIN_DOC_{hash}===` / `===BEGIN_CONTEXT_{hash}===`).

---

## 3. Feature Flags & Safe Defaults

| Flag | Default | Scope |
|---|---|---|
| `SIMPLIFY_ON_UPLOAD` | `False` | Gate automatic simplification after upload |
| `READING_GRADE_TARGET` | `8` | Target plain-English reading level |
| `FAITHFULNESS_JUDGE_ENABLED` | `True` | Distinct-tier L2 faithfulness judge when available |
| `NLI_CHECK_ENABLED` | `False` | Optional L3 local `CrossEncoder` (`requirements-ml.txt`) |
| `RETRIEVAL_MODE` | `"dense"` | `"dense"`, `"bm25"`, `"hybrid"`, `"hybrid_rerank"` |
| `LLM_CALL_LOGGING` | `True` | Anonymized telemetry writes to `llm_call_logs` |
| `CITATION_VERIFY_ENABLED` | `False` | Verify chat claims/citations and enforce abstention |

---

## 4. Deployment Order and Rollback

Because SQLAlchemy ORM models (`backend/app/models/database_models.py`) directly map new nullable columns on **`clauses`** (`start_char`, `end_char`, `offset_confidence`) and **`chat_messages`** (`grounding_score`), as well as the new tables **`clause_explanations`**, **`explanation_feedback`**, and **`llm_call_logs`**, new application code will fail queries if started against an un-migrated schema.

### Safe Forward Deployment Sequence
1. **Back up the database first:** Take a snapshot or `pg_dump` backup of the PostgreSQL / Supabase database before running any DDL.
2. **Migrate the schema BEFORE deploying new code:** Run Alembic against the target database so the chain reaches `e5f6a7b8c9d0` (`b2c3d4e5f6a7 -> c3d4e5f6a7b8 -> d4e5f6a7b8c9 -> e5f6a7b8c9d0`):
   ```bash
   cd backend
   alembic upgrade head
   alembic current   # verify head = e5f6a7b8c9d0
   ```
3. **Deploy application code:** Roll out updated backend API/worker containers (with `CITATION_VERIFY_ENABLED=false` and `RETRIEVAL_MODE=dense` initially) and updated frontend build (`Vercel`).
4. **Verify health & smoke endpoints:** Check `GET /health` and confirm existing reads work before enabling optional feature flags.

### Safe Rollback Sequence
1. **Toggle feature flags off first (zero downtime):** Set `CITATION_VERIFY_ENABLED=false`, `RETRIEVAL_MODE=dense`, and `SIMPLIFY_ON_UPLOAD=false` if isolating a feature regression.
2. **Roll back application containers BEFORE running schema downgrades:** Deploy the prior application image so ORM code no longer selects Phase 1–3 columns (`clauses.start_char..offset_confidence`, `chat_messages.grounding_score`) or tables.
3. **Optionally downgrade schema migrations** (only after old code is live and verified, and after taking a backup):
   ```bash
   cd backend
   alembic downgrade d4e5f6a7b8c9   # revert Phase 3 (drops chat_messages.grounding_score)
   # or earlier revisions cleanly in reverse order
   ```

---

## 5. Touch-Point Register (Plan v1.1 + Approved Amendments `#1`–`#13`)

| ID | File | Responsibility Across Phases 0–3 |
|---|---|---|
| `B1` | `backend/app/models/database_models.py` | Nullable `Clause` offsets, `ClauseExplanation`, `ExplanationFeedback`, `LLMCallLog`, `ChatMessage.grounding_score` |
| `B2` | `backend/app/models/schemas.py` | List fields, Phase 1 comprehension schemas, Phase 3 citation verdict / readability schemas |
| `B3` | `backend/app/core/config.py` | Safe default flags across Phases 0–3 |
| `B4` | `backend/app/api/v1/routers/documents/__init__.py` | Include `comprehension.router` |
| `B5`–`B7` | `documents/{crud,chat,analysis}.py` | P0 contract fixes, flagged retrieval + chat citation verification passthrough |
| `B8` | `backend/app/services/chat_service.py` | `retrieve_chunks()` + flagged `verify_answer_citations()` |
| `B9` | `backend/app/services/llm_service.py` | `_logged_call` telemetry wrapper around transport helpers |
| `B10`–`B12` | `workers/tasks.py`, `workers/celery_app.py`, `main.py` | P0 idempotency, `comprehension_tasks` include, `admin_metrics` mount |
| `B14`–`B16` | `analytics_etl_service.py`, `data_quality_service.py`, `pyproject.toml`, `requirements.txt` | P0 fixes, pytest markers, pinned `rapidfuzz`, `rank-bm25`, `textstat`, `PyYAML` |
| `F1`–`F7` | Frontend pages, `client.ts`, `document-chat-drawer.tsx`, `layout.tsx`, `admin/page.tsx` | P0 contract & UI cleanups, Pane 1 span highlight, plain-English UI, citation badges |
| `R1`–`R4` | `.github/workflows/ci.yml`, `DESIGN.md`, `n8n_workflow.json`, `README.md` | CI lint + marker selection, design alignment, real benchmark reporting |

See also the [2-Minute Demo Script](./demo-script.md) and [User Study Protocol](../user_study/protocol.md).
