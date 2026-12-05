"""Reihenfolge der Aufrufe im Kostenbuch (ki-dev-ablauf-l5zk).

Die Aufruf-IDs sind fest vorgegeben, sodass ihr Suffix gegen die
tatsächliche Reihenfolge sortiert."""

from dataclasses import asdict

import pytest

from ki_dev.adapter.executors.contract import TurnResult, TurnStatus
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner import history
from ki_dev.runner.call_ledger import CallLedger
from ki_dev.runner.safety import SafetyLimits, SafetyStop
from ki_dev.usage import normalize_claude_cli_result
from ki_dev.usage_accounting import UsageAttribution, UsagePurpose

FIRST = "op-00000001-ffff"
SECOND = "op-00000001-0000"
SESSION = "worker-session"


def ledger_for(tmp_path):
    store = RunStore(tmp_path, "lauf")
    store.initialize({"safety_limits": asdict(SafetyLimits())})
    return CallLedger(store)


def attribution(session_id):
    return UsageAttribution(
        bead_id="b", task_revision="r", family_id="f",
        family_revision="fr", role="worker",
        purpose=UsagePurpose.IMPLEMENTATION, session_id=session_id,
    )


def book(ledger, call_id, cost):
    usage = {
        "input_tokens": 1, "output_tokens": 1,
        "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0,
        "cost_usd": cost,
    }
    event = normalize_claude_cli_result(
        usage, cli_version="2.1.272", session_id=SESSION,
    )
    ledger.record_usage(call_id, event, f"turn:{call_id}", summary=True)
    ledger.finish(call_id, TurnResult(
        TurnStatus.OK, 0, "ok", "", (), 1.0, usage=usage,
    ), None)


def call(ledger, call_id, cost, session_id=None):
    ledger.reserve(
        call_id, "op-00000001", True, "claude-cli",
        attribution=attribution(session_id),
    )
    book(ledger, call_id, cost)


def legacy_call(ledger, call_id, cost, session_id=None):
    """Startdatensatz ohne ``seq`` (Altdaten)."""
    path = ledger.store.run_dir / "calls" / f"{call_id}-start.json"
    ledger.store._write_once(path, {
        "operation": "op-00000001",
        "metered": True,
        "provider": "claude-cli",
        "attribution": asdict(attribution(session_id)),
    })
    book(ledger, call_id, cost)


def start(ledger, call_id):
    path = ledger.store.run_dir / "calls" / f"{call_id}-start.json"
    return ledger.store._load_json(path)


def rewrite_start(ledger, call_id, **fields):
    path = ledger.store.run_dir / "calls" / f"{call_id}-start.json"
    value = {**ledger.store._load_json(path), **fields}
    path.unlink()
    ledger.store._write_once(path, value)


def test_calls_of_one_operation_follow_reservation_order(tmp_path):
    ledger = ledger_for(tmp_path)
    call(ledger, FIRST, 3.75)
    call(ledger, SECOND, 4.05, SESSION)
    report = ledger.usage_report()
    assert [c.call_id for c in report.calls] == [FIRST, SECOND]
    assert [c.cost_usd for c in report.calls] == pytest.approx(
        [3.75, 0.30]
    )
    assert ledger.totals()["cost_usd"] == pytest.approx(4.05)


def test_reserve_counts_existing_start_files(tmp_path):
    ledger = ledger_for(tmp_path)
    legacy_call(ledger, "op-00000001-aaaa", 1.0)
    call(ledger, FIRST, 2.0, SESSION)
    call(ledger, SECOND, 3.0, SESSION)
    assert "seq" not in start(ledger, "op-00000001-aaaa")
    assert start(ledger, FIRST)["seq"] == 2
    assert start(ledger, SECOND)["seq"] == 3
    # Beide fortsetzend, Suffixe umgekehrt: nur seq ordnet richtig.
    report = ledger.usage_report()
    assert [c.call_id for c in report.calls] == [
        "op-00000001-aaaa", FIRST, SECOND,
    ]
    assert [c.cost_usd for c in report.calls] == pytest.approx(
        [1.0, 1.0, 1.0]
    )


def test_decreasing_sum_within_one_operation_still_stops(tmp_path):
    ledger = ledger_for(tmp_path)
    call(ledger, FIRST, 2.32)
    call(ledger, SECOND, 1.46, SESSION)
    with pytest.raises(
        SafetyStop,
        match=r"Lauf lauf, Sitzung worker-session: "
        r"Claude-Kostensumme gesunken von 2.32 auf 1.46 USD",
    ):
        ledger.totals()


@pytest.mark.parametrize(("value", "rule"), [
    (None, "type"), ("1", "type"), (0, "minimum"), (True, "type"),
    (False, "type"),
])
def test_invalid_seq_is_rejected_without_raw_value(
    tmp_path, value, rule,
):
    ledger = ledger_for(tmp_path)
    call(ledger, FIRST, 1.0)
    rewrite_start(ledger, FIRST, seq=value)
    with pytest.raises(RunStoreError) as error:
        ledger.usage_report()
    assert str(error.value) == (
        f"ungueltiger Laufnachweis calls/{FIRST}-start.json: "
        f"seq ({rule})"
    )


def test_duplicate_seq_is_an_error(tmp_path):
    ledger = ledger_for(tmp_path)
    call(ledger, FIRST, 1.0)
    call(ledger, SECOND, 2.0, SESSION)
    rewrite_start(ledger, SECOND, seq=1)
    with pytest.raises(RunStoreError, match="doppelte Reihenfolge seq"):
        ledger.totals()


def legacy_run(tmp_path):
    """Nachbild von ebene-i5lnj2-1: die Sitzung anlegend mit 3.75,
    fortsetzend mit 4.05, Suffixe umgekehrt sortiert."""
    ledger = ledger_for(tmp_path)
    legacy_call(ledger, FIRST, 3.75)
    legacy_call(ledger, SECOND, 4.05, SESSION)
    return ledger


def test_legacy_run_orders_creating_before_continuing_call(tmp_path):
    ledger = legacy_run(tmp_path)
    assert ledger.totals()["cost_usd"] == pytest.approx(4.05)
    report = ledger.usage_report()
    assert [c.call_id for c in report.calls] == [FIRST, SECOND]
    assert [c.cost_usd for c in report.calls] == pytest.approx(
        [3.75, 0.30]
    )
    ledger.store.save_record({
        "flow": "flow", "digest": "digest", "machine": {},
        "pending": None, "data": {}, "limits": {},
        "halt_reason": "Pause", "revision": 0, "line": 0,
        "attempts": 0, "status": "stopped", "state": "halt",
    })
    assert history.run_history(ledger.store)


def test_new_call_after_legacy_run_is_counted_last(tmp_path):
    ledger = legacy_run(tmp_path)
    new = "op-00000001-0001"
    call(ledger, new, 4.40, SESSION)
    assert start(ledger, new)["seq"] == 3
    report = ledger.usage_report()
    assert [c.call_id for c in report.calls] == [FIRST, SECOND, new]
    assert report.calls[-1].cost_usd == pytest.approx(0.35)
    assert ledger.totals()["cost_usd"] == pytest.approx(4.40)


def test_legacy_calls_continuing_one_session_are_undetermined(tmp_path):
    ledger = ledger_for(tmp_path)
    legacy_call(ledger, FIRST, 4.05, SESSION)
    legacy_call(ledger, SECOND, 3.75, SESSION)
    message = (
        r"Reihenfolge der Aufrufe op-00000001 unbestimmt \(Altdaten\)"
    )
    with pytest.raises(RunStoreError, match=message):
        ledger.usage_report()
    with pytest.raises(RunStoreError, match=message) as error:
        ledger.totals()
    assert SESSION not in str(error.value)
    assert "gesunken" not in str(error.value)
    assert "4.05" not in str(error.value)


def test_several_creating_legacy_calls_stay_readable(tmp_path):
    ledger = ledger_for(tmp_path)
    legacy_call(ledger, FIRST, 2.0)
    legacy_call(ledger, SECOND, 1.0)
    report = ledger.usage_report()
    assert [c.call_id for c in report.calls] == [SECOND, FIRST]
