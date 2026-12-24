import pytest

from ki_dev.adapter.executors.contract import TurnResult, TurnStatus
from ki_dev.run_store import RunStore
from ki_dev.runner.call_ledger import CallLedger
from ki_dev.runner.safety import SafetyLimits, SafetyStop

USAGE = {
    "input_tokens": 10,
    "output_tokens": 20,
    "cache_read_input_tokens": 100,
    "cache_creation_input_tokens": 30,
    "cost_usd": 0.2,
}


def test_cost_limit_keeps_safety_stop_message(tmp_path):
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

    assert str(stopped.value) == (
        "Claude-Kostengrenze erreicht: 0.2 USD "
        "(Profil: limits.run.max_claude_cost_usd = 0.1)"
    )
