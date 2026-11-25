from dataclasses import asdict

import pytest

from ki_dev.adapter.executors.contract import TurnResult, TurnStatus
from ki_dev.run_store import RunStore
from ki_dev.runner import history
from ki_dev.runner.call_ledger import CallLedger
from ki_dev.runner.limits import limit_reasons
from ki_dev.runner.safety import SafetyLimits, SafetyStop
from ki_dev.usage import normalize_claude_cli_result


def ledger_for(tmp_path):
    store = RunStore(tmp_path, "lauf")
    store.initialize({"safety_limits": asdict(SafetyLimits())})
    return CallLedger(store)


def record(ledger, number, cost, session):
    call_id = f"op-{number:08d}-abc"
    usage = {
        "input_tokens": 1, "output_tokens": 1,
        "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0,
        "cost_usd": cost,
    }
    ledger.reserve(call_id, "work", True, "claude-cli")
    event = normalize_claude_cli_result(
        usage, cli_version="2.1.272", session_id=session,
    )
    ledger.record_usage(call_id, event, f"turn:{call_id}", summary=True)
    ledger.finish(call_id, TurnResult(
        TurnStatus.OK, 0, "ok", "", (), 1.0, usage=usage,
    ), None)
    return call_id


def test_session_cost_and_run_limit(tmp_path):
    ledger = ledger_for(tmp_path)
    for number, cost in ((1, 1.46), (11, 2.32), (24, 2.89)):
        record(ledger, number, cost, "worker")
    report = ledger.usage_report()
    assert [call.cost_usd for call in report.calls] == pytest.approx(
        [1.46, 0.86, 0.57]
    )
    assert [call.session_cost_usd for call in report.calls] == [
        1.46, 2.32, 2.89,
    ]
    path = (
        ledger.store.run_dir / "calls" / "op-00000011-abc-result.json"
    )
    assert ledger.store._load_json(path)["session_cost_usd"] == 2.32
    totals = ledger.totals()
    assert totals["cost_usd"] == pytest.approx(2.89)
    limits = {
        "run": asdict(SafetyLimits(max_claude_cost_usd=5)), "role": {},
    }
    assert not any("Kostengrenze" in reason for reason in limit_reasons(
        {"role": "work", **totals}, limits,
    ))


def test_sessions_are_independent_and_legacy_results_work(tmp_path):
    ledger = ledger_for(tmp_path)
    entries = (
        (1, 1.46, "worker"), (11, 0.5, "review"),
        (24, 2.32, "worker"), (33, 0.8, "review"),
    )
    for number, cost, session in entries:
        call_id = record(ledger, number, cost, session)
        path = ledger.store.run_dir / "calls" / f"{call_id}-result.json"
        result = ledger.store._load_json(path)
        result.pop("session_cost_usd")
        path.unlink()
        ledger.store._write_once(path, result)
    assert ledger.totals()["cost_usd"] == pytest.approx(3.12)
    costs = [c.cost_usd for c in ledger.usage_report().calls]
    assert costs == pytest.approx([1.46, 0.5, 0.86, 0.3])


def test_decreasing_sum_is_an_error(tmp_path):
    ledger = ledger_for(tmp_path)
    record(ledger, 1, 2.32, "worker")
    record(ledger, 11, 1.46, "worker")
    with pytest.raises(SafetyStop, match=r"lauf.*worker.*2.32.*1.46"):
        ledger.totals()


def test_missing_session_is_charged_fully(tmp_path):
    ledger = ledger_for(tmp_path)
    record(ledger, 1, 1.46, None)
    record(ledger, 11, 2.32, None)
    report = ledger.usage_report()
    assert sum(c.cost_usd for c in report.calls) == pytest.approx(3.78)
    assert all(c.cost_session_missing for c in report.calls)
    ledger.store.save_record({
        "flow": "flow",
        "digest": "digest",
        "machine": {},
        "pending": None,
        "data": {},
        "limits": {},
        "halt_reason": "Pause",
        "revision": 0,
        "line": 0,
        "attempts": 0,
        "status": "stopped",
        "state": "halt",
    })
    text = "\n".join(history.run_history(ledger.store))
    assert "Sitzung fehlt, Kosten voll gezählt" in text
