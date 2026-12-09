"""
Unit tests for Phase 3 evaluation scripts (run_citation_eval.py and run_faithfulness_eval.py),
verifying development dataset detection/FP metrics, --file option support, L1-only marking,
and --live distinct-tier judge vs prerequisite error handling.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.services.llm_service import LLMService
from evals.run_citation_eval import DEFAULT_DATASET_PATH as CITATION_DEV_SET
from evals.run_citation_eval import evaluate_citation_dataset
from evals.run_faithfulness_eval import DEFAULT_DATASET_PATH as EXPLAIN_DEV_SET
from evals.run_faithfulness_eval import evaluate_explain_faults


def test_citation_eval_development_set_and_custom_file(tmp_path: Path):
    """Offline dev eval marks L1 only and catches all seeded citation faults with zero false positives."""
    report = evaluate_citation_dataset(CITATION_DEV_SET, live=False)
    assert report["dataset_role"] == "development_set"
    assert report["evaluation_mode"] == "L1 only"
    assert report["l1_only"] is True
    assert report["total_cases"] == 26
    assert report["faults_caught"] == report["faults_total"]
    assert report["false_positives"] == 0

    custom = tmp_path / "heldout_smoke.jsonl"
    custom.write_text(
        json.dumps(
            {
                "id": "custom-1",
                "kind": "fault",
                "fault_type": "wrong_number",
                "claim": "Notice is 90 days.",
                "cited_chunk": "Either party may terminate upon 30 days notice.",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    custom_report = evaluate_citation_dataset(custom, live=False)
    assert custom_report["dataset_role"] == "held_out_or_custom_file"
    assert custom_report["faults_total"] == 1
    assert custom_report["faults_caught"] == 1


def test_citation_and_faithfulness_live_prerequisites_and_mocked_judge(monkeypatch):
    """--live errors cleanly without judge tier, and succeeds when a distinct tier is available."""
    llm = LLMService()
    monkeypatch.setattr(llm, "anthropic_api_key", "")
    monkeypatch.setattr(llm, "gemini_api_key", "")
    monkeypatch.setattr(llm, "api_key", "")
    monkeypatch.setattr("app.services.ollama_service.OllamaService.check_health", staticmethod(lambda: False))

    with pytest.raises(RuntimeError, match="OLLAMA_BASE_URL"):
        evaluate_citation_dataset(CITATION_DEV_SET, live=True, llm_service=llm)

    with pytest.raises(RuntimeError, match="distinct judge tier"):
        evaluate_explain_faults(EXPLAIN_DEV_SET, live=True, generator_tier="gemini", llm_service=llm)

    offline_faith = evaluate_explain_faults(EXPLAIN_DEV_SET, live=False, generator_tier="gemini", llm_service=llm)
    assert offline_faith["evaluation_mode"] == "L1 only"
    assert offline_faith["l1_only"]["faults_caught"] == 12
    assert offline_faith["l1_only"]["false_positives"] == 0
    assert offline_faith["l1_plus_l2_judge"]["status"] == "skipped_no_live_judge"

    # Mock distinct-tier judge (ollama while generator_tier=gemini)
    monkeypatch.setattr(
        llm,
        "_execute_ollama_request",
        lambda *a, **kw: {
            "response": '{"results": [{"idx": 0, "verdict": "supported", "reason": "Matches", "omitted_critical_terms": []}]}'
        },
    )
    live_faith = evaluate_explain_faults(EXPLAIN_DEV_SET, live=True, generator_tier="gemini", llm_service=llm)
    assert live_faith["evaluation_mode"] == "L1 + L2 judge"
    assert live_faith["l1_plus_l2_judge"]["faults_caught"] == 12
    assert live_faith["l1_plus_l2_judge"]["false_positives"] == 0


def test_user_study_analyzer_empty_and_paired_csv(tmp_path: Path):
    """analyze_study.py handles empty CSV and paired treatment vs control calculations."""
    import importlib.util

    study_script = Path(__file__).resolve().parent.parent.parent / "docs" / "user_study" / "analyze_study.py"
    spec = importlib.util.spec_from_file_location("analyze_study", study_script)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    empty_csv = tmp_path / "empty.csv"
    empty_csv.write_text(
        "participant_id,order_group,passage_id,condition,score,max_score,time_seconds,clarity_rating,notes\n",
        encoding="utf-8",
    )
    empty_res = mod.analyze_csv(empty_csv)
    assert empty_res["participants_n"] == 0
    assert empty_res["status"] == "empty_dataset"

    paired_csv = tmp_path / "study.csv"
    paired_csv.write_text(
        "\n".join(
            [
                "participant_id,order_group,passage_id,condition,score,max_score,time_seconds,clarity_rating,notes",
                "P01,AB,A,control_legal,2,4,120,2,",
                "P01,AB,B,treatment_plain,4,4,80,5,",
                "P02,BA,B,control_legal,3,4,110,3,",
                "P02,BA,A,treatment_plain,4,4,70,4,",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    paired_res = mod.analyze_csv(paired_csv)
    assert paired_res["participants_n"] == 2
    assert paired_res["paired_n"] == 2
    assert paired_res["conditions"]["treatment_plain"]["accuracy_mean"] == 1.0
    assert paired_res["paired_treatment_minus_control"]["accuracy_delta_ci95"]["mean_delta"] == 0.375
    assert paired_res["paired_treatment_minus_control"]["time_seconds_delta_ci95"]["mean_delta"] == -40.0
    assert "n=2" in paired_res["caveats"][0]
