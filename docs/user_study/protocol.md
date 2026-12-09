# Non-Lawyer Contract Comprehension User Study Protocol

> **Status:** Scaffolding ready (`0` participants run to date). This document defines the planned study protocol and analytical caveats; no study results are claimed or included yet.

## 1. Study Goal & Hypothesis
Evaluate whether providing **source-linked plain-English explanations** alongside original contract text (`treatment_plain`) improves factual comprehension accuracy and reduces reading time for non-lawyer readers compared to reading **original contract clauses only** (`control_legal`).

## 2. Participants & Recruitment Target
- **Target sample size (`n`):** **5 to 15 adult participants** who are non-lawyers (no JD/LLB degree or formal legal practice experience) and fluent readers of English.
- **Sample-size limitation:** With `n = 5..15`, statistical power is limited to medium/large within-subject differences. All findings must be reported with exact sample size (`n`), paired confidence intervals, and explicit warnings against over-generalization.

## 3. Experimental Design (Counterbalanced Within-Subject)
Each participant completes **two counterbalanced blocks** across two distinct sample contract passages (`Passage A` and `Passage B`) drawn exclusively from synthetic sample documents in `test-documents/`:

| Counterbalance Group | Block 1 | Block 2 |
|---|---|---|
| **Order AB** (`even` participant IDs) | `Passage A` in `control_legal` | `Passage B` in `treatment_plain` |
| **Order BA** (`odd` participant IDs) | `Passage B` in `control_legal` | `Passage A` in `treatment_plain` |
| **Order CD** *(4-cell full counterbalance if `n >= 8`)* | Rotate passage-condition assignment | Ensure each passage appears equally in both conditions |

- **Condition A (`control_legal`):** Original legal text only (raw clause text in the document viewer).
- **Condition B (`treatment_plain`):** Original legal text plus source-linked plain-English explanation panel (with faithfulness status badge and source-highlight click/hover). Any clause marked `unverified` retains the mandatory "Review the original text first" reveal gate.

## 4. Procedure Per Session (~15–20 Minutes Total)
1. **Informed consent:** Participant reads and agrees to [consent.md](./consent.md).
2. **Short orientation (2 min):** Facilitator demonstrates the neutral viewer controls (including clicking a sentence to highlight source wording) without coaching on answers.
3. **Block 1 (timed):** Participant reads the assigned passage under the assigned condition and answers 4 multiple-choice questions (`score / 4`). Facilitator records wall-clock `time_seconds` from display of passage to submission of the 4th answer.
4. **Block 2 (timed):** Repeat with the second passage under the alternate condition.
5. **Post-task clarity rating:** Participant rates clarity (`1`–`5`) and shares qualitative observations (e.g., whether highlighting built or reduced trust).
6. **Record results:** Append anonymized rows to a study copy of `results_template.csv` (never commit real participant identifiers to the repository).

## 5. Analysis Plan
Run `analyze_study.py` on the completed CSV:
```bash
python docs/user_study/analyze_study.py --input path/to/study_results.csv
```
Report:
- Exact participant count `n` and drop-outs (if any)
- Mean & median accuracy (`score / max_score`) per condition
- Mean & median reading/completion time (`time_seconds`) per condition
- Mean paired difference (`treatment_plain - control_legal`) with seeded 95% bootstrap confidence interval
- Honest reporting of limitations (small `n`, synthetic sample contracts, lab task vs live legal decision-making)
