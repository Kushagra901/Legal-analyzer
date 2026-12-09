# Retrieval Evaluation Report

Contracts evaluated: **5** | Queries: **205**

## CUAD-Derived Retrieval Matrix

| Chunking | Mode | Recall@3 | Recall@5 | Recall@8 | MRR | nDCG@10 | Mode AUROC | Dense Signal AUROC | p50 ms | p95 ms |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| A | dense | 0.5563 | 0.6150 | 0.7817 | 0.5232 | 0.5195 | 0.7841 | 0.7841 | 4.86 | 11.26 |
| A | bm25 | 0.5352 | 0.6127 | 0.8146 | 0.4870 | 0.5117 | 0.6938 | 0.7841 | 14.43 | 24.87 |
| A | hybrid | 0.5634 | 0.6596 | 0.7817 | 0.5687 | 0.5612 | 0.4509 | 0.7841 | 13.97 | 33.61 |

## Paired Bootstrap 95% CIs & Default Switch Check (Hybrid vs Dense)

| Chunking | n (answerable / contracts) | Recall@5 Delta [95% CI] | MRR Delta [95% CI] | nDCG@10 Delta [95% CI] | Added p95 ms (<= 50 ms) | Switch Eligible |
|---|---:|---|---|---|---:|---|
| A | 71 / 5 | +0.0446 [-0.0352, +0.1268] | +0.0455 [-0.0069, +0.1013] | +0.0417 [+0.0058, +0.0781] | +22.35 (pass) | no |

_Manual QA set (`qa_manual.jsonl`) is currently empty (awaiting owner labels)._
