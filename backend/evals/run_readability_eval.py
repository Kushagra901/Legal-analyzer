"""
Readability measurement runner across sample contracts in ../test-documents/ (Phase 3 Task 3.3 / 3.9).

Measures source clause Flesch-Kincaid reading grades vs plain-English explanation
grades across all extracted clauses in test-documents/, tracking generator tier counts
and reporting honest caveats if LLM tiers fall back to extractive rules.
"""

from __future__ import annotations

import json
import sys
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
from app.services.llm_service import LLMService
from app.services.ocr_service import OCRService
from app.services.readability_service import APPROX_READABILITY_NOTE, compute_readability
from app.services.simplification_service import SimplificationService


def run_readability_eval(test_docs_dir: Path) -> dict:
    """Measure source and explained reading grades across sample documents."""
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
    db.add(User(id=user_id, email="read-eval@example.com", role="user"))
    db.commit()

    tier_counts: Counter[str] = Counter()
    all_source_grades: list[float] = []
    all_explained_grades: list[float] = []
    llm_source_grades: list[float] = []
    llm_explained_grades: list[float] = []
    per_clause: list[dict] = []

    for path in sorted(p for p in test_docs_dir.iterdir() if p.is_file()):
        text, method, confidence = ocr.process_document(str(path))
        doc_id = uuid.uuid4()
        db.add(Document(id=doc_id, user_id=user_id, filename=path.name, status="completed"))
        db.flush()
        db.add(ExtractedText(id=uuid.uuid4(), document_id=doc_id, content=text, method=method, parsing_confidence=confidence))
        db.commit()

        analysis = llm.analyze_contract(text)
        for idx, cdata in enumerate(analysis.get("clauses") or []):
            ctext = str(cdata.get("clause_text") or "").strip() if isinstance(cdata, dict) else ""
            if not ctext:
                continue
            clause = Clause(
                id=uuid.uuid4(),
                document_id=doc_id,
                clause_type=str(cdata.get("clause_type") or f"Clause {idx + 1}"),
                clause_text=ctext,
                category=str(cdata.get("category") or "General"),
                confidence_score=float(cdata.get("confidence_score") or 0.9),
            )
            db.add(clause)
            db.commit()
            db.refresh(clause)

            exp = simplifier.explain_clause(db, clause, language="en", force=True)
            tier_counts[exp.generator_tier] += 1
            src_m = compute_readability(ctext, "en")
            exp_m = compute_readability(exp.explanation_text, "en")

            if src_m.flesch_kincaid_grade is not None:
                all_source_grades.append(src_m.flesch_kincaid_grade)
            if exp_m.flesch_kincaid_grade is not None:
                all_explained_grades.append(exp_m.flesch_kincaid_grade)
            if exp.generator_tier != "rules":
                if src_m.flesch_kincaid_grade is not None:
                    llm_source_grades.append(src_m.flesch_kincaid_grade)
                if exp_m.flesch_kincaid_grade is not None:
                    llm_explained_grades.append(exp_m.flesch_kincaid_grade)

            per_clause.append(
                {
                    "filename": path.name,
                    "clause_type": clause.clause_type,
                    "generator_tier": exp.generator_tier,
                    "source_grade": src_m.flesch_kincaid_grade,
                    "explained_grade": exp_m.flesch_kincaid_grade,
                }
            )

    db.close()
    engine.dispose()

    def _avg(vals: list[float]) -> float | None:
        return round(sum(vals) / len(vals), 2) if vals else None

    return {
        "documents_count": len([p for p in test_docs_dir.iterdir() if p.is_file()]),
        "clauses_evaluated": len(per_clause),
        "generator_tier_counts": dict(tier_counts),
        "all_clauses_mean_source_grade": _avg(all_source_grades),
        "all_clauses_mean_explained_grade": _avg(all_explained_grades),
        "llm_explained_n": len(llm_explained_grades),
        "llm_clauses_mean_source_grade": _avg(llm_source_grades),
        "llm_clauses_mean_explained_grade": _avg(llm_explained_grades),
        "note": APPROX_READABILITY_NOTE,
        "per_clause": per_clause,
    }


def main() -> None:
    report = run_readability_eval(BACKEND_DIR.parent / "test-documents")
    out_path = BACKEND_DIR / "evals" / "reports" / "readability_eval.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "per_clause"}, indent=2))


if __name__ == "__main__":
    main()
