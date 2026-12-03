# Legal Analyzer — Phase 0 Baseline Report

**Captured At:** 2026-12-03  
**Git Baseline Tag:** `v1-baseline` (`71ee9c1`)  
**Phase 0 Branch:** `phase-0-stabilize`  

---

## 1. CUAD 30-Contract Clause Extraction Baseline (Live Run vs Saved Audit)

**Command Executed:**
```bash
cd backend
.\.venv\Scripts\python.exe -m scripts.evaluate_contracts --cuad-path ./data/CUAD_v1.json --num-contracts 30 --seed 42 --output-json ./evals/reports/baseline/cuad_real_30_phase0_rerun.json
```

**Active LLM Tier Recorded:**
- **Tier Used for Clause Extraction:** **Tier 2 — Gemini API (`gemini-3.1-flash-lite`)** (`30/30` contract clause extractions returned `HTTP/1.1 200 OK` with `0` rule-based parser fallbacks).
- **Higher Tiers:** Tier 0 (`Ollama`) was unhealthy/offline locally (`OllamaService.check_health()` returned `False`); Tier 1 (`Anthropic Claude`) was unconfigured (`ANTHROPIC_API_KEY` unset).
- **Compliance Side-Effect Note:** Two secondary compliance-check calls (Contract #8 and Contract #16) hit transient `429 Too Many Requests` after retries and fell back to the rule-based compliance checker; CUAD clause extraction (`analyze_contract`) was unaffected (`58` total `200 OK` Gemini calls across `60` total pipeline calls).

### Side-by-Side Comparison (`CUAD_v1.json`, `30` contracts, `seed=42`)

| Metric | Saved Audit (`cuad_real_30_benchmark.json`) | Phase 0 Live Re-run (`cuad_real_30_phase0_rerun.json`) | Delta |
|---|---|---|---|
| **LLM Tier** | Historical saved audit reference | Tier 2: Gemini `gemini-3.1-flash-lite` (`30/30` OK) | Verified live |
| **Macro Precision** | `0.6721` (`67.21%`) | `0.6387` (`63.87%`) | `-0.0334` |
| **Macro Recall** | `0.5086` (`50.86%`) | `0.5234` (`52.34%`) | `+0.0148` |
| **Macro F1** | `0.5354` | `0.5444` | `+0.0090` |
| **Micro Precision** | `0.8357` (`83.57%`) | `0.8299` (`82.99%`) | `-0.0058` |
| **Micro Recall** | `0.5801` (`58.01%`) | `0.5801` (`58.01%`) | `0.0000` |
| **Micro F1** | `0.6848` | `0.6829` | `-0.0019` |
| **Non-zero F1 Categories** | `31 / 41` | `30 / 41` | `-1` |
| **Tier Counts (Strong / Moderate / Low)** | `16` / `9` / `16` | `17` / `10` / `14` | `+1 Strong`, `-2 Low` |
| **Runtime (seconds)** | `903.16 s` | `224.47 s` (`7.5 s/contract`) | Faster API response |

### Focus Categories (F1 Score)

| Category | Saved Audit F1 | Phase 0 Live Re-run F1 |
|---|---|---|
| Governing Law | `1.0000` | `1.0000` |
| Agreement Date | `0.9474` | `0.9655` |
| Anti-Assignment | `0.8636` | `0.9130` |
| Insurance | `0.9565` | `0.9524` |

### Read-Only Reference Artifacts Preserved
- [cuad_real_30_benchmark.json](file:///d:/legal/backend/evals/reports/baseline/cuad_real_30_benchmark.json) — Saved pre-Phase-0 30-contract CUAD benchmark.
- [cuad_real_30_phase0_rerun.json](file:///d:/legal/backend/evals/reports/baseline/cuad_real_30_phase0_rerun.json) — Phase 0 live Gemini re-run (`seed=42`, `30` contracts).
- [benchmark_results.json](file:///d:/legal/backend/evals/reports/baseline/benchmark_results.json) & [benchmark_after_fixes.json](file:///d:/legal/backend/evals/reports/baseline/benchmark_after_fixes.json) — Legacy 5-contract synthetic (`MOCK_CUAD_CONTRACTS`) development artifacts preserved read-only; **not** used as baseline metrics.

---

## 2. Software Engineering Baseline (Post-Phase 0 Stabilize)

| Check | Command | Result | Coverage / Runtime |
|---|---|---|---|
| **Backend Lint** | `.\.venv\Scripts\ruff.exe check .` | Passed (`0` errors) | — |
| **Backend Full Tests** | `.\.venv\Scripts\pytest.exe --cov=app --cov-report=term-missing --tb=short -q` | **288 passed**, 0 failed (78 warnings) | **83%** (`4996` stmts, `860` miss), `138.87 s` |
| **Backend Fast CI Selection** | `.\.venv\Scripts\pytest.exe -m "not slow and not postgres" --cov=app --cov-report=term-missing --cov-fail-under=75 -q` | **257 passed**, 31 deselected, 0 failed | **78.62%** (`4996` stmts, `1068` miss), `48.52 s` |
| **Frontend Typecheck** | `npx tsc --noEmit` | Passed (`0` errors) | — |
| **Frontend Lint** | `npm run lint` | Passed (`0` errors, `0` warnings) | — |
| **Frontend Unit Tests** | `npm test` | **8 files, 21 passed**, 0 failed | `20.82 s` |
| **Frontend Build** | `npm run build` | **not verified in agent environment** (proxy/offline `next/font/google` fetch restriction; to be run locally by owner) | — |
