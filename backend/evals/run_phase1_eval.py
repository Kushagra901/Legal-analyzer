"""
Phase 1 acceptance and metrics evaluation script.

1. Measures L1 adversarial fault detection rate & false-positive rate against
   evals/datasets/explain_faults.jsonl (offline, deterministic).
2. Runs OCR + clause extraction + SimplificationService.explain_clause across all
   6 files in ../test-documents/ to measure sentence link rate, status shares,
   generator/judge tier shares, L1 vs L2 disagreement rate, and p50/p95 latencies.

Writes structured report JSON to evals/reports/phase1_acceptance.json.
"""

from __future__ import annotations

import json
import math
import statistics
import sys
import time
import uuid
from collections import Counter
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import Base
from app.models.database_models import Clause, Document, ExtractedText, User
from app.services.faithfulness_service import FaithfulnessService
from app.services.llm_service import LLMService
from app.services.ocr_service import OCRService
from app.services.simplification_service import SimplificationService


def percentile(values: list[float], pct: float) -> float:
    """Compute linear-interpolated percentile cleanly."""
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(ordered[0], 4)
    k = (len(ordered) - 1) * (pct / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return round(ordered[int(k)], 4)
    return round(ordered[f] + (ordered[c] - ordered[f]) * (k - f), 4)


def run_l1_fault_benchmark(dataset_path: Path) -> dict:
    """Evaluate L1 deterministic faithfulness checks on injected faults and controls."""
    svc = FaithfulnessService()
    faults_total = 0
    faults_caught = 0
    controls_total = 0
    controls_false_pos = 0
    failures: list[str] = []

    for line in dataset_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        res = svc.check_sentence_l1(item["source_quote"], item["sentence"], link_method="exact")
        if item["kind"] == "fault":
            faults_total += 1
            if not res["passed"]:
                faults_caught += 1
            else:
                failures.append(f"Missed fault {item['id']} ({item['fault_type']})")
        else:
            controls_total += 1
            if not res["passed"]:
                controls_false_pos += 1
                failures.append(f"False positive {item['id']}: {res['issues']}")

    return {
        "dataset": str(dataset_path.relative_to(BACKEND_DIR)),
        "faults_total": faults_total,
        "faults_caught": faults_caught,
        "detection_rate_pct": round((faults_caught / faults_total) * 100, 2) if faults_total else 0.0,
        "controls_total": controls_total,
        "false_positives": controls_false_pos,
        "false_positive_rate_pct": round((controls_false_pos / controls_total) * 100, 2) if controls_total else 0.0,
        "failures": failures,
    }


def run_test_documents_eval(test_docs_dir: Path) -> dict:
    """Extract and explain clauses across all files in test-documents/ and record metrics."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    ocr = OCRService()
    llm = LLMService()
    simplifier = SimplificationService(llm_service=llm)

    db = TestingSession()
    user_id = uuid.uuid4()
    db.add(User(id=user_id, email="eval-p1@example.com", role="user"))
    db.commit()

    doc_files = sorted(p for p in test_docs_dir.iterdir() if p.is_file())
    per_doc: list[dict] = []
    latencies_by_tier: dict[str, list[float]] = {}
    link_counts: Counter[str] = Counter()
    status_counts: Counter[str] = Counter()
    sent_verdict_counts: Counter[str] = Counter()
    tier_counts: Counter[str] = Counter()
    judge_tier_counts: Counter[str] = Counter()
    l1_l2_comparable = 0
    l1_l2_disagreements = 0
    total_sentences = 0
    total_clauses = 0

    for path in doc_files:
        text, method, confidence = ocr.process_document(str(path))
        doc_id = uuid.uuid4()
        db.add(Document(id=doc_id, user_id=user_id, filename=path.name, status="completed"))
        db.flush()
        db.add(
            ExtractedText(
                id=uuid.uuid4(),
                document_id=doc_id,
                content=text,
                method=method,
                parsing_confidence=confidence,
            )
        )
        db.commit()

        analysis = llm.analyze_contract(text)
        extracted_clauses = analysis.get("clauses") or []
        doc_clauses = 0
        doc_sentences = 0
        doc_linked = 0

        for idx, cdata in enumerate(extracted_clauses):
            if not isinstance(cdata, dict) or not str(cdata.get("clause_text") or "").strip():
                continue
            cid = uuid.uuid4()
            clause = Clause(
                id=cid,
                document_id=doc_id,
                clause_type=str(cdata.get("clause_type") or f"Clause {idx + 1}"),
                clause_text=str(cdata["clause_text"]),
                category=str(cdata.get("category") or cdata.get("clause_category") or "General"),
                confidence_score=float(cdata.get("confidence_score") or 0.9),
            )
            db.add(clause)
            db.commit()
            db.refresh(clause)

            t0 = time.perf_counter()
            exp = simplifier.explain_clause(db, clause, language="en", force=True)
            elapsed = time.perf_counter() - t0

            total_clauses += 1
            doc_clauses += 1
            tier_counts[exp.generator_tier] += 1
            judge_tier_counts[exp.judge_tier or "none"] += 1
            status_counts[exp.faithfulness_status] += 1
            latencies_by_tier.setdefault(exp.generator_tier, []).append(elapsed)

            for s in exp.sentences or []:
                total_sentences += 1
                doc_sentences += 1
                lm = str(s.get("link_method") or "none")
                link_counts[lm] += 1
                if lm != "none":
                    doc_linked += 1
                sent_verdict_counts[str(s.get("faithfulness") or "unsupported")] += 1
                checks = s.get("checks") or {}
                entailment = checks.get("entailment")
                if entailment in ("supported", "partial", "unsupported"):
                    l1_l2_comparable += 1
                    l1_passed = bool(checks.get("facts_ok") and checks.get("modal_ok") and checks.get("negation_ok"))
                    l2_passed = entailment == "supported"
                    if l1_passed != l2_passed:
                        l1_l2_disagreements += 1

        per_doc.append(
            {
                "filename": path.name,
                "ocr_method": method,
                "text_chars": len(text),
                "clauses_evaluated": doc_clauses,
                "sentences": doc_sentences,
                "linked_sentences": doc_linked,
                "link_rate_pct": round((doc_linked / doc_sentences) * 100, 2) if doc_sentences else 0.0,
            }
        )

    db.close()
    linked_total = sum(v for k, v in link_counts.items() if k != "none")
    latency_stats = {
        tier: {
            "count": len(vals),
            "p50_seconds": round(statistics.median(vals), 4),
            "p95_seconds": percentile(vals, 95),
        }
        for tier, vals in latencies_by_tier.items()
    }

    return {
        "documents_count": len(doc_files),
        "clauses_evaluated": total_clauses,
        "sentences_total": total_sentences,
        "sentences_linked": linked_total,
        "link_rate_pct": round((linked_total / total_sentences) * 100, 2) if total_sentences else 0.0,
        "link_method_breakdown": dict(link_counts),
        "clause_status_counts": dict(status_counts),
        "sentence_verdict_counts": dict(sent_verdict_counts),
        "generator_tier_counts": dict(tier_counts),
        "judge_tier_counts": dict(judge_tier_counts),
        "l1_l2_comparable_sentences": l1_l2_comparable,
        "l1_l2_disagreements": l1_l2_disagreements,
        "l1_l2_disagreement_rate_pct": (
            round((l1_l2_disagreements / l1_l2_comparable) * 100, 2) if l1_l2_comparable else 0.0
        ),
        "latency_by_tier": latency_stats,
        "per_document": per_doc,
    }


def main() -> None:
    l1_res = run_l1_fault_benchmark(BACKEND_DIR / "evals" / "datasets" / "explain_faults.jsonl")
    docs_res = run_test_documents_eval(BACKEND_DIR.parent / "test-documents")
    out = {
        "l1_fault_benchmark": l1_res,
        "test_documents_acceptance": docs_res,
    }
    out_path = BACKEND_DIR / "evals" / "reports" / "phase1_acceptance.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
