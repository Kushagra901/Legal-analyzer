# Retrieval Evaluation Report

Contracts evaluated: **5** | Queries: **205**

## CUAD-Derived Retrieval Matrix

| Chunking | Mode | Recall@3 | Recall@5 | Recall@8 | MRR | nDCG@10 | Abstention AUROC | p50 ms | p95 ms |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| A | dense | 0.5563 | 0.6150 | 0.7817 | 0.5232 | 0.5195 | 0.7841 | 2.07 | 3.91 |
| A | bm25 | 0.5352 | 0.6127 | 0.8146 | 0.4870 | 0.5117 | 0.6938 | 5.61 | 11.18 |
| A | hybrid | 0.5634 | 0.6596 | 0.7817 | 0.5687 | 0.5612 | 0.4509 | 6.75 | 16.25 |

_Manual QA set (`qa_manual.jsonl`) is currently empty (awaiting owner labels)._
