"""Unit tests for SharedEvaluationBudgetLedger ceiling enforcement and billing distinction."""

from pathlib import Path

import pytest

from tathvyn.common.exceptions import BudgetExhaustedError
from tathvyn.evaluation.budget_ledger import SharedEvaluationBudgetLedger


def test_ledger_enforces_hard_ceiling_persists_and_separates_billing(tmp_path: Path) -> None:
    """Verify pre-call reserve blocks overspend, persists across instances, and separates actual_billed_usd."""
    ledger_file = tmp_path / "eval_ledger.json"
    ledger = SharedEvaluationBudgetLedger(max_authorized_usd=0.02, ledger_path=ledger_file, run_label="step1")

    r1 = ledger.try_reserve("gemini_llm", "generate_structured", estimated_usd=0.012)
    ledger.settle(r1, prompt_tokens=1000, output_tokens=500, metered_estimated_usd=0.008, succeeded=True)

    # Second instance loading identical file sees prior committed spend
    ledger2 = SharedEvaluationBudgetLedger(max_authorized_usd=0.02, ledger_path=ledger_file, run_label="step2")
    with pytest.raises(BudgetExhaustedError):
        ledger2.try_reserve("gemini_llm", "generate_structured", estimated_usd=0.015)

    summary = ledger2.summary()
    assert summary["total_attempts"] == 1
    assert summary["succeeded_attempts"] == 1
    assert summary["estimated_reserved_usd_sum"] == pytest.approx(0.012, abs=1e-6)
    assert summary["metered_estimated_consumption_usd"] == pytest.approx(0.008, abs=1e-6)
    assert summary["actual_billed_usd"] is None
