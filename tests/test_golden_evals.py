"""Pytest wrapper for AskCorp's Golden Dataset + LLM-as-a-Judge Evaluation Suite."""

import os
import pytest

from evals.run_evals import run_golden_eval_suite


@pytest.mark.eval
def test_golden_eval_suite_meets_quality_gate():
    """Run golden evals (full 15 cases when ASKCORP_FULL_EVAL=1, or 5 core cases in fast CI)."""
    limit = 15 if os.getenv("ASKCORP_FULL_EVAL", "0") == "1" else 5
    report = run_golden_eval_suite(limit=limit, use_llm_judge=True)
    assert report["total_cases"] == limit
    assert report["pass_rate"] >= 80.0, f"Eval pass rate too low: {report}"
    assert report["avg_groundedness"] >= 3.5, f"Groundedness too low: {report}"
