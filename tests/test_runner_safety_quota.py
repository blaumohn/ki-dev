from __future__ import annotations

from dataclasses import asdict

import pytest

from ki_dev.adapter.executors.contract import (
    TurnResult,
    TurnStatus,
)
from ki_dev.adapter.executors.quota_contract import (
    QuotaMeasurement,
    QuotaStatus,
)
from ki_dev.flow.binding import BindingError
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner.call_ledger import CallLedger
from ki_dev.runner.limits import (
    EMPTY_FLOW_SCHEMA,
    RUN_DEFAULTS,
    RUN_SCHEMA,
    resolve,
)
from ki_dev.runner.quota_baseline import QuotaBaseline
from ki_dev.runner.safety import SafetyLimits
from tests.guard_helpers import MeasuringBooked, quota
from tests.test_quota_guard import UNMEASURED, measured_rows
from tests.test_runner_dispatch_budget import _booked_runner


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
    """Ungültiger Verbrauch bleibt als Lücke lesbar; Bericht und
    Summen scheitern nicht daran."""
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
    report = ledger.usage_report()
    assert report.total == 0
    assert "external_effect_unknown" in report.calls[0].gaps
    assert "Ungueltiger Verbrauch: cost_usd" in ledger.totals()["gaps"]


# --- Kontingentrichtlinie (ki-dev-ablauf-6700.2) ---------------------


def test_quota_policy_defaults_are_run_limits():
    assert RUN_DEFAULTS["claude_quota_max_age_s"] == 1800
    assert RUN_DEFAULTS["unmeasured_quota"] == "run"
    assert set(RUN_SCHEMA["required"]) >= {
        "claude_quota_max_age_s", "unmeasured_quota",
    }
    limits = resolve({}, (), {}, EMPTY_FLOW_SCHEMA, phases=1)
    assert limits["run"]["unmeasured_quota"] == "run"


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("unmeasured_quota", "egal"),
        ("claude_quota_max_age_s", 0),
        ("quota_wait_max_s", -1),
        ("quota_wait_max_s", 1.5),
    ],
)
def test_invalid_quota_policy_names_its_path(name, value):
    with pytest.raises(BindingError) as error:
        resolve(
            {"run": {name: value}}, (), {}, EMPTY_FLOW_SCHEMA, phases=1
        )
    assert str(error.value).startswith(f"limits.run.{name}")
    assert str(value) not in str(error.value)


def _drop_quota_policy(run, value=None):
    record = run.store.load_record()
    for name in ("claude_quota_max_age_s", "unmeasured_quota"):
        del record["limits"]["run"][name]
    if value is not None:
        record["limits"]["run"]["unmeasured_quota"] = value
    run.store.save_record(record)


def test_old_run_without_quota_policy_resumes_with_defaults(tmp_path):
    worker = MeasuringBooked(["done"])
    review = MeasuringBooked(["PASS"])
    worker.quota = quota(95.0)
    executors = {"worker": worker, "review": review}
    run = _booked_runner(tmp_path, executors)
    assert run.start({})["status"] == "stopped"
    _drop_quota_policy(run)
    worker.quota = QuotaMeasurement(QuotaStatus.PENDING)
    again = _booked_runner(tmp_path, executors)
    assert again.resume()["status"] == "finished"
    assert again.model.limits["run"]["claude_quota_max_age_s"] == 1800
    assert measured_rows(again)[-2]["reason"].startswith(UNMEASURED)


def test_old_run_with_invalid_quota_policy_is_rejected(tmp_path):
    worker = MeasuringBooked(["done"])
    worker.quota = quota(95.0)
    run = _booked_runner(tmp_path, {"worker": worker})
    assert run.start({})["status"] == "stopped"
    _drop_quota_policy(run, "egal")
    again = _booked_runner(tmp_path, {"worker": worker})
    with pytest.raises(Exception, match="unmeasured_quota") as error:
        again.resume()
    assert "egal" not in str(error.value)
