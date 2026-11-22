from __future__ import annotations

from dataclasses import asdict

import pytest

from ki_dev.adapter.executors.contract import (
    TurnResult,
    TurnStatus,
)
from ki_dev.flow_ops.implement.machine import Limits
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner.call_ledger import CallLedger, recorded_usage
from ki_dev.runner.quota_baseline import QuotaBaseline
from ki_dev.runner.safety import SafetyLimits
from tests.runner_safety_helpers import (
    runtime,
)
from tests.runtime_fakes import (
    FakeReviewer,
    FakeWorker,
    _task,
)


def test_quota_baseline_window_rollover_resets_to_zero(tmp_path):
    """Ein anderes ``resets_at`` heisst: das Kontingent hat sich real
    erneuert. Ohne Rollover-Erkennung wuerde ein niedriger neuer
    Messwert gegen eine alte, hohe Basislinie faelschlich als grosser
    negativer oder -- im umgekehrten Fall wie hier -- ein frischer,
    tatsaechlich kleiner Verbrauch faelschlich als grosses Delta
    gegen eine alte, sehr niedrige Basislinie erscheinen."""
    store = RunStore(tmp_path, "run-x")
    baseline = QuotaBaseline(store)
    baseline.delta_percent("worker", 1.0, resets_at=1000)
    # Fenster wechselt (anderes resets_at); ohne Reset waere das
    # Delta 15.0 - 1.0 = 14.0 statt der korrekten 0.0 fuer ein
    # frisches Fenster.
    assert baseline.delta_percent("worker", 15.0, resets_at=2000) == 0.0



def test_quota_baseline_persists_across_new_instance_same_store(
    tmp_path,
):
    """Die Basislinie ueberlebt Resume/Prozessneustart unveraendert,
    solange das Fenster dasselbe bleibt (kein stiller Reset)."""
    store = RunStore(tmp_path, "run-x")
    QuotaBaseline(store).delta_percent("worker", 40.0, resets_at=1000)
    fresh = QuotaBaseline(RunStore(tmp_path, "run-x"))
    assert fresh.delta_percent("worker", 48.0, resets_at=1000) == 8.0



def test_quota_baseline_is_independent_per_role(tmp_path):
    store = RunStore(tmp_path, "run-x")
    baseline = QuotaBaseline(store)
    baseline.delta_percent("worker", 10.0, resets_at=1000)
    baseline.delta_percent("review", 70.0, resets_at=1000)
    assert baseline.delta_percent("worker", 12.0, resets_at=1000) == 2.0
    assert baseline.delta_percent("review", 74.0, resets_at=1000) == 4.0



def test_quota_baseline_rejects_resets_at_regression(tmp_path):
    """Ein resets_at UNTER der gespeicherten Basislinie ist kein
    legitimer neuer Fensterstand (ein echter Rollover erhoeht
    resets_at immer), sondern ein widerspruechlicher Messwert --
    er wird gemeldet, nicht als stiller Reset uebernommen."""
    store = RunStore(tmp_path, "run-x")
    baseline = QuotaBaseline(store)
    baseline.delta_percent("worker", 50.0, resets_at=2000)
    with pytest.raises(RunStoreError, match="widerspruechlich"):
        baseline.delta_percent("worker", 5.0, resets_at=1000)



def test_executor_without_measures_is_neither_reserved_nor_booked(
    tmp_path,
):
    """``measures = []`` (manual, mock): kein Wächter, keine
    Reservierung, keine Buchung."""
    worker, reviewer = FakeWorker(), FakeReviewer(["PASS"])
    with runtime(
        tmp_path,
        worker,
        reviewer,
        safety_limits=SafetyLimits(max_agent_calls=1),
    ) as run:
        result = run.start(_task("guard"), Limits())

    assert result.status == "passed"
    assert worker.calls == reviewer.calls == 1
    assert not (RunStore(tmp_path, "guard").run_dir / "calls").exists()



@pytest.mark.parametrize("drift", [-60, -1, 1, 60])
def test_quota_baseline_treats_jitter_as_the_same_window(
    tmp_path, drift
):
    """Codex meldet dasselbe Fensterende um Sekunden versetzt; das ist
    weder Widerspruch noch Rollover, das Delta zählt weiter."""
    store = RunStore(tmp_path, "run-jitter")
    baseline = QuotaBaseline(store)
    baseline.delta_percent("worker", 40.0, resets_at=10_000)
    assert baseline.delta_percent(
        "worker", 55.0, resets_at=10_000 + drift
    ) == pytest.approx(15.0)



def test_quota_baseline_follows_drift_without_summing_it(tmp_path):
    store = RunStore(tmp_path, "run-drift")
    baseline = QuotaBaseline(store)
    baseline.delta_percent("worker", 40.0, resets_at=10_000)
    for step in (1, 2, 3):
        delta = baseline.delta_percent(
            "worker", 50.0, resets_at=10_000 + step * 50
        )
        assert delta == pytest.approx(10.0)



@pytest.mark.parametrize(
    ("resets_at", "expected"), [(10_061, 0.0), (9_939, None)]
)
def test_quota_baseline_keeps_rollover_and_contradiction_beyond_jitter(
    tmp_path, resets_at, expected
):
    store = RunStore(tmp_path, "run-beyond")
    baseline = QuotaBaseline(store)
    baseline.delta_percent("worker", 40.0, resets_at=10_000)
    if expected is None:
        with pytest.raises(RunStoreError, match="widerspruechliche"):
            baseline.delta_percent("worker", 55.0, resets_at=resets_at)
    else:
        assert baseline.delta_percent(
            "worker", 55.0, resets_at=resets_at
        ) == pytest.approx(expected)



def test_stored_invalid_usage_leaves_reports_readable(tmp_path):
    """Ein Halt wegen ungültigen Verbrauchs darf nicht beim Schreiben
    seiner Haltnotiz scheitern: sie liest ``recorded_usage``."""
    store = RunStore(tmp_path, "invalid")
    store.initialize({"safety_limits": asdict(SafetyLimits())})
    ledger = CallLedger(store)
    ledger.reserve("call-1", "worker", True)
    valid = {
        "input_tokens": 10,
        "output_tokens": 20,
        "cache_read_input_tokens": 0,
        "cache_creation_input_tokens": 0,
    }
    ledger.finish(
        "call-1",
        TurnResult(
            TurnStatus.OK,
            0,
            "",
            "",
            (),
            1.0,
            usage={**valid, "cost_usd": -1},
        ),
        None,
    )
    assert recorded_usage(store) == (0, 0.0)
    report = ledger.usage_report()
    assert "external_effect_unknown" in report.calls[0].gaps
    assert "Ungueltiger Verbrauch: cost_usd" in ledger.totals()["gaps"]



