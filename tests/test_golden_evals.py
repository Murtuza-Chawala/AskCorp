"""Credential-free quality gates, including isolation and judge failure semantics."""

import pytest

from app.database import get_conn
from evals import run_evals


@pytest.mark.eval
def test_golden_eval_suite_meets_quality_gate():
    report = run_evals.run_golden_eval_suite()
    assert report["total_cases"] == 15
    assert report["passed_cases"] == 15, [d for d in report["details"] if not d["passed"]]
    assert report["provider"] == "local"
    assert report["avg_groundedness"] is None
    assert all(d["groundedness_score"] is None for d in report["details"])
    with get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) FROM eval_runs").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM it_tickets").fetchone()[0] == 2  # seed only
        for table in ("pending_hitl", "traces", "chat_runs", "audit_logs"):
            assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


def test_judge_outage_does_not_award_a_passing_grade(monkeypatch):
    def offline(*args, **kwargs):
        raise RuntimeError("unavailable")

    monkeypatch.setattr(run_evals, "invoke_with_fallback", offline)
    score, reason = run_evals._judge_groundedness("query", "answer", [])
    assert score is None and "unavailable" in reason
