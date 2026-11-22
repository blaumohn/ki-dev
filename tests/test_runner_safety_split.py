from pathlib import Path

import pytest

from ki_dev.adapter.executors.contract import TurnResult, TurnStatus
from ki_dev.run_store import RunStore
from ki_dev.runner.call_ledger import CallLedger
from ki_dev.runner.safety import SafetyLimits, SafetyStop
from tests.runner_safety_helpers import USAGE


@pytest.mark.parametrize(
    "filename",
    [
        "safety.py",
        "call_ledger.py",
        "call_usage.py",
        "quota_baseline.py",
        "stagnation.py",
    ],
)
def test_safety_modules_have_at_most_400_lines(filename):
    root = Path(__file__).resolve().parents[1]
    path = root / "src" / "ki_dev" / "runner" / filename
    assert len(path.read_text(encoding="utf-8").splitlines()) <= 400


def test_cost_limit_keeps_safety_stop_message(tmp_path):
    # Grenzfall aus test_budget_blocks_next_paid_call: 0,2 > 0,1 USD.
    ledger = CallLedger(RunStore(tmp_path, "guard"))
    ledger.reserve("call-1", "worker", True, "claude-cli")
    ledger.finish(
        "call-1",
        TurnResult(TurnStatus.OK, 0, "Bau", "", (), 1.0, usage=USAGE),
        None,
    )

    with pytest.raises(SafetyStop) as stopped:
        ledger.reserve(
            "call-2", "worker", True, "claude-cli",
            limits=SafetyLimits(max_claude_cost_usd=0.1),
        )

    assert str(stopped.value) == "Claude-Kostengrenze erreicht: 0.2 USD"
