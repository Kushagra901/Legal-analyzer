# Legal Analyzer Evaluation Harness (`backend/evals`)

Phase 1 faithfulness and Phase 2 retrieval/telemetry evaluation tools.

## Contents
- `datasets/explain_faults.jsonl`: 20 seeded faithfulness fault/control pairs (Phase 1).
- `datasets/qa_manual.jsonl`: Empty schema template for owner-labeled manual QA items over `test-documents/` native files (`sample-nda-test-document.pdf`, `sample-lease-agreement-test-document.pdf`, `sample-contract.docx`, `safe-agreement-real.docx.docx`).
- `tools/label_helper.py`: Prints extracted contract text with `[start, end)` character offsets for accurate gold-span annotation in `qa_manual.jsonl`.
- `build_cuad_retrieval_gold.py`: Builds CUAD-derived retrieval gold items using `load_cuad_dataset` (`scripts/evaluate_contracts.py`) and `random.seed(42)` sampling.
- `metrics.py`: Retrieval metrics (`Recall@3/@5/@8`, `MRR`, `nDCG@10`), Appendix E 50% overlap hit rule, exact AUROC abstention scoring, and latency percentiles.
- `run_retrieval_eval.py`: Benchmarks `dense`, `bm25`, `hybrid`, and `hybrid_rerank` across chunking variants `A` (`legal_chunker.py`), `B` (800/150 fixed windows), and `C` (`A` + section headings) with on-disk embedding caching.
- `run_long_doc_benchmark.py`: Compares `S1` whole-doc vs `S2` dense vs `S3` hybrid/rerank across concatenated ~50-page and ~100-page contracts.
- `thresholds.yaml` & `fixtures/`: Offline CI thresholds and cached 5-contract embeddings used by `.github/workflows/evals.yml` with zero API keys.

## Manual QA Schema (`datasets/qa_manual.jsonl`)
Each line is one JSON object using `extracted_text.content` coordinates produced by `label_helper.py`:
```json
{"id": "qa-0001", "doc": "test-documents/sample-nda-test-document.pdf", "question": "How long do confidentiality obligations last after termination?", "type": "obligation", "answerable": true, "gold_spans": [{"start": 4310, "end": 4602}], "gold_answer": "Five years after termination.", "labeler": "kushagra"}
```
Supported `type` values: `lookup | obligation | termination | liability | definition | multi_hop | unanswerable`.
Include at least 8 `answerable: false` items and 6 `multi_hop` items before running manual-QA reporting.
