from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict

import pytest

from ki_dev.run_store import RunStore
from ki_dev.runner.call_ledger import CallLedger
from ki_dev.runner.quota_baseline import QuotaBaseline
from ki_dev.runner.safety import SafetyLimits, SafetyStop

USAGE = {
    "input_tokens": 10,
    "output_tokens": 20,
    "cache_read_input_tokens": 100,
    "cache_creation_input_tokens": 30,
    "cost_usd": 0.2,
}


def test_started_call_without_result_is_not_free_after_restart(
    tmp_path,
):
    store = RunStore(tmp_path, "guard")
    store.initialize({"safety_limits": asdict(SafetyLimits())})
    CallLedger(store).reserve("call-1", "worker", True)
    with pytest.raises(SafetyStop, match="ungeklaert"):
        CallLedger(store).reserve(
            "call-2", "worker", True, limits=SafetyLimits()
        )


@pytest.mark.parametrize(
    "result,calls,has_gap",
    [
        ({"started": False}, 0, False),
        ({"started": True}, 1, True),
        ({}, 1, True),
        (None, 1, True),
    ],
    ids=["nicht-gestartet", "gestartet", "altbeleg", "offen"],
)
def test_call_count_requires_evidence_of_no_start(
    tmp_path, result, calls, has_gap
):
    store = RunStore(tmp_path, "count")
    ledger = CallLedger(store)
    ledger.reserve("call-1", "worker", True)
    if result is not None:
        store._write_once(
            store.run_dir / "calls/call-1-result.json", result
        )
    totals = ledger.totals()
    assert totals["calls"] == calls
    assert bool(totals["gaps"]) is has_gap


def test_concurrent_reservations_cannot_bypass_limit(tmp_path):
    store = RunStore(tmp_path, "guard")
    store.initialize({"safety_limits": asdict(SafetyLimits())})

    def reserve(number):
        try:
            CallLedger(store).reserve(
                f"call-{number}",
                "worker",
                True,
                limits=SafetyLimits(),
            )
            return True
        except SafetyStop:
            return False

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(reserve, range(2)))
    assert sorted(outcomes) == [False, True]


def test_reconcile_real_call_requires_usage(tmp_path):
    store = RunStore(tmp_path, "guard")
    store.initialize({"safety_limits": asdict(SafetyLimits())})
    ledger = CallLedger(store)
    ledger.reserve("call-1", "worker", True)
    with pytest.raises(SafetyStop, match="Verbrauchsnachweis"):
        ledger.reconcile("call-1", {"summary": "fertig"})
    ledger.reconcile("call-1", {"summary": "fertig", "usage": USAGE})
    ledger.reserve("call-2", "review", True)


def test_quota_baseline_first_measurement_returns_zero_delta(tmp_path):
    store = RunStore(tmp_path, "run-x")
    baseline = QuotaBaseline(store)
    assert baseline.delta_percent("worker", 40.0, resets_at=1000) == 0.0


def test_quota_baseline_same_window_returns_growth(tmp_path):
    store = RunStore(tmp_path, "run-x")
    baseline = QuotaBaseline(store)
    baseline.delta_percent("worker", 40.0, resets_at=1000)
    assert (
        baseline.delta_percent("worker", 55.0, resets_at=1000) == 15.0
    )
