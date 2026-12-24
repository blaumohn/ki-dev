"""Kontingentreserve und Rollen-Delta werden vor Aufrufen geprüft.

PENDING erlaubt die erste Antwortmessung. Fehlende und nicht
unterstützte Pflichtmessungen stoppen dagegen den Lauf.
"""

import pytest

from ki_dev.adapter.executors.codex_cli import CodexCliAdapter
from ki_dev.adapter.executors.quota_contract import (
    QuotaMeasurement,
    QuotaStatus,
)
from ki_dev.flow.binding import BindingError
from ki_dev.runner.limits import (
    EMPTY_FLOW_SCHEMA,
    resolve,
)
from tests.guard_helpers import (
    FAR_FUTURE,
    MeasuringBooked,
    answer_decision,
    assert_guard_stop,
    decision_runner,
    halt_note,
    quota,
)
from tests.test_runner_dispatch_budget import _booked_runner


def test_delta_budget_blocks_once_role_baseline_growth_exceeds_it(
    tmp_path,
):
    worker = MeasuringBooked(["done", "done"])
    review = MeasuringBooked(["decision", "PASS"])
    worker.quota = review.quota = quota(10.0)
    run = decision_runner(tmp_path, worker, review)
    assert run.start({}, limits={"role": {"review": {
        "max_usage_delta_percentage_points": 20.0,
    }}})["status"] == "awaiting_input"
    baseline = run.store.run_dir / "quota/review.json"
    before = baseline.read_bytes()

    review.quota = quota(35.0)
    result = answer_decision(tmp_path, run)
    assert result["status"] == "stopped"
    assert (
        "Aufgaben-Delta-Budget erreicht für review" in result["reason"]
    )
    assert "25 Prozentpunkte >= Budget 20" in result["reason"]
    assert len(review.prompts) == 1
    assert baseline.read_bytes() == before


def test_low_delta_and_high_remaining_continues_same_session(tmp_path):
    worker = MeasuringBooked(["done"])
    review = MeasuringBooked(["PASS"])
    worker.quota = review.quota = quota(10.0)
    run = _booked_runner(tmp_path, {"worker": worker, "review": review})
    assert run.start({})["status"] == "finished"
    assert len(worker.prompts) == len(review.prompts) == 1
    assert worker.session_id == review.session_id == "sess-1"


def test_min_remaining_percent_blocks_regardless_of_delta(tmp_path):
    worker = MeasuringBooked(["done"])
    worker.quota = quota(95.0)
    review = MeasuringBooked(["PASS"])
    run = _booked_runner(tmp_path, {"worker": worker, "review": review})
    result = run.start(
        {}, limits={"run": {"min_remaining_percent": 10}},
    )
    assert_guard_stop(
        run, result,
        "Kontingentreserve unterschritten für worker: 5 % < 10 %",
    )
    assert "Delta-Budget" not in result["reason"]
    assert worker.prompts == review.prompts == []
    assert not (run.store.run_dir / "calls").exists()


def test_both_blockers_are_reported_together(tmp_path):
    worker = MeasuringBooked(["done", "done"])
    review = MeasuringBooked(["decision", "PASS"])
    worker.quota = review.quota = quota(50.0)
    run = decision_runner(tmp_path, worker, review)
    assert run.start({}, limits={"role": {"review": {
        "max_usage_delta_percentage_points": 10.0,
    }}})["status"] == "awaiting_input"

    review.quota = quota(92.0)
    result = answer_decision(tmp_path, run)
    assert result["status"] == "stopped"
    assert (
        "Aufgaben-Delta-Budget erreicht für review" in result["reason"]
    )
    assert (
        "Kontingentreserve unterschritten für review"
        in result["reason"]
    )
    assert len(review.prompts) == 1


def test_resets_at_regression_is_reported_not_crashed(tmp_path):
    worker = MeasuringBooked(["done", "done"])
    review = MeasuringBooked(["decision", "PASS"])
    worker.quota = review.quota = quota(50.0, resets_at=2000)
    run = decision_runner(tmp_path, worker, review)
    assert run.start({})["status"] == "awaiting_input"

    review.quota = quota(5.0, resets_at=1000)
    result = answer_decision(tmp_path, run)
    assert result["status"] == "stopped"
    assert "widerspruechlich" in result["reason"]
    assert "review" in result["reason"]
    assert len(review.prompts) == 1


def test_unavailable_quota_measurement_blocks_with_own_reason(tmp_path):
    worker = MeasuringBooked(["done"], transport="codex-cli")
    worker.quota = QuotaMeasurement(
        QuotaStatus.UNAVAILABLE,
        detail="Codex-Rollout fehlt oder ist mehrdeutig",
    )
    run = _booked_runner(tmp_path, {"worker": worker})
    result = run.start({})
    assert_guard_stop(
        run, result, "Fuenfstundenkontingent-Messwert", "fehlt",
        "mehrdeutig", "session=sess-1",
    )
    assert "Budget erreicht" not in result["reason"]
    assert worker.prompts == []
    assert not (run.store.run_dir / "calls").exists()


def test_unsupported_quota_measurement_also_blocks(tmp_path):
    worker = MeasuringBooked(["done"])
    worker.quota = QuotaMeasurement(QuotaStatus.UNSUPPORTED)
    run = _booked_runner(tmp_path, {"worker": worker})
    assert_guard_stop(
        run, run.start({}), "Fuenfstundenkontingent-Messwert",
        "unsupported",
    )
    assert worker.prompts == []


def test_pending_quota_measurement_allows_the_call(tmp_path):
    worker = MeasuringBooked(["done"])
    worker.quota = QuotaMeasurement(QuotaStatus.PENDING)
    review = MeasuringBooked(["PASS"])
    run = _booked_runner(tmp_path, {"worker": worker, "review": review})
    result = run.start({})
    assert result["status"] == "finished"
    assert result["reason"] is None
    assert len(worker.prompts) == 1


@pytest.mark.parametrize("percent", [0.0, 99.99])
def test_min_remaining_percent_boundary_values_valid(percent):
    limits = resolve(
        {"run": {"min_remaining_percent": percent}}, (), {},
        EMPTY_FLOW_SCHEMA, phases=1,
    )
    assert limits["run"]["min_remaining_percent"] == percent


@pytest.mark.parametrize("percent", [-1.0, 100.0, 101.0, float("nan")])
def test_min_remaining_percent_outside_range_rejected(percent):
    with pytest.raises(BindingError, match="min_remaining_percent"):
        resolve(
            {"run": {"min_remaining_percent": percent}}, (), {},
            EMPTY_FLOW_SCHEMA, phases=1,
        )


@pytest.mark.parametrize(
    "run_limits", [None, {"min_remaining_percent": None}],
)
def test_invalid_run_limits_fail_before_measurement(
    tmp_path, monkeypatch, run_limits,
):
    def unexpected():
        pytest.fail("Keine Messung bei ungültigen Laufgrenzen")

    worker = MeasuringBooked(["done"])
    monkeypatch.setattr(worker, "measure_context", unexpected)
    monkeypatch.setattr(worker, "measure_quota", unexpected)
    run = _booked_runner(tmp_path, {"worker": worker})
    with pytest.raises(BindingError, match=r"limits\.run"):
        run.start({}, limits={"run": run_limits})
    assert worker.prompts == []
    assert run.store.load_record() is None
    assert not (run.store.run_dir / "calls").exists()


def test_handoff_names_the_quota_pause_reason(tmp_path):
    worker = MeasuringBooked(["done"], transport="codex-cli")
    worker.quota = quota(95.0)
    run = _booked_runner(tmp_path, {"worker": worker})
    result = run.start({})
    assert result["status"] == "stopped"
    assert "Kontingentreserve" in halt_note(run)["reason"]


def test_usage_delta_budget_is_per_role_not_shared(tmp_path):
    worker = MeasuringBooked(["done"])
    review = MeasuringBooked(["PASS"])
    worker.quota = quota(80.0)
    review.quota = quota(5.0)
    run = _booked_runner(tmp_path, {"worker": worker, "review": review})
    result = run.start({}, limits={"role": {"worker": {
        "max_usage_delta_percentage_points": 5.0,
    }}})
    assert result["status"] == "finished"
    assert len(worker.prompts) == len(review.prompts) == 1


def test_event_log_names_transitions_and_calls(tmp_path):
    worker = MeasuringBooked(["done"])
    worker.quota = QuotaMeasurement(QuotaStatus.PENDING)
    review = MeasuringBooked(["PASS"])
    run = _booked_runner(tmp_path, {"worker": worker, "review": review})
    assert run.start({})["status"] == "finished"
    events = run.store.load_events()
    assert any(
        row["state"] == "implement" and row["event"] == "done"
        and row["adapter"] == worker.spec.name
        for row in events
    )
    assert any(
        row["event"] == "start" and row["region"] == "operation"
        for row in events
    )


# --- Ersatzwert und unmeasured_quota (ki-dev-ablauf-6700.2) ----------

NOW = 1_000_000
UNMEASURED = "Kontingent ungemessen für worker"


def account(used_percent, age_s):
    return QuotaMeasurement(
        QuotaStatus.ACCOUNT, used_percent, FAR_FUTURE,
        measured_at=NOW - age_s,
    )


def clocked_runner(tmp_path, executors):
    run = _booked_runner(tmp_path, executors)
    run.turns.meter.clock = lambda: NOW
    return run


def measured_rows(run):
    return [
        row for row in run.store.load_events()
        if row["event"] == "measured" and row["region"] == "operation"
    ]


def codex_pending(tmp_path, monkeypatch):
    """Echter Codex-Adapter ohne Sitzungsdateien: neue Sitzung."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    worker = MeasuringBooked(["done"], transport="codex-cli")
    worker.measure_quota = lambda: CodexCliAdapter().measure_quota(None)
    return worker


def test_fresh_account_value_below_reserve_stops_before_the_call(
    tmp_path,
):
    worker = MeasuringBooked(["done"])
    worker.quota = account(98.0, age_s=60)
    run = clocked_runner(tmp_path, {"worker": worker})
    limits = {"run": {"min_remaining_percent": 25}}
    result = run.start({}, limits=limits)
    assert_guard_stop(
        run, result, "Kontingentreserve unterschritten für worker",
        "2 % < 25 %",
    )
    assert worker.prompts == []


@pytest.mark.parametrize("policy", ["run", "halt"])
def test_stale_account_value_counts_as_unmeasured(tmp_path, policy):
    worker = MeasuringBooked(["done"])
    review = MeasuringBooked(["PASS"])
    worker.quota = account(98.0, age_s=1801)
    run = clocked_runner(tmp_path, {"worker": worker, "review": review})
    result = run.start({}, limits={"run": {"unmeasured_quota": policy}})
    assert "Kontingentreserve" not in (result["reason"] or "")
    note = measured_rows(run)[0].get("reason", "")
    assert note.startswith(UNMEASURED) is (policy == "run")
    if policy == "halt":
        assert_guard_stop(run, result, UNMEASURED)
        assert worker.prompts == []
    else:
        assert result["status"] == "finished"


def test_account_value_builds_no_role_baseline(tmp_path):
    worker = MeasuringBooked(["done"])
    review = MeasuringBooked(["PASS"])
    worker.quota = review.quota = account(40.0, age_s=0)
    run = clocked_runner(tmp_path, {"worker": worker, "review": review})
    assert run.start({})["status"] == "finished"
    row = measured_rows(run)[0]
    assert "reason" not in row
    assert not (run.store.run_dir / "quota").exists()


def test_unmeasured_run_starts_and_notes_the_measured_row(tmp_path):
    worker = MeasuringBooked(["done"])
    worker.quota = QuotaMeasurement(QuotaStatus.PENDING)
    review = MeasuringBooked(["PASS"])
    run = _booked_runner(tmp_path, {"worker": worker, "review": review})
    result = run.start({})
    assert result["status"] == "finished"
    assert len(worker.prompts) == 1
    rows = measured_rows(run)
    assert rows[0]["reason"] == (
        "Kontingent ungemessen für worker; Aufruf ohne Messwert "
        "(unmeasured_quota = run)"
    )
    assert "reason" not in rows[1]


def test_unmeasured_halt_stops_before_the_call(tmp_path):
    worker = MeasuringBooked(["done"])
    worker.quota = QuotaMeasurement(QuotaStatus.PENDING)
    run = _booked_runner(tmp_path, {"worker": worker})
    result = run.start({}, limits={"run": {"unmeasured_quota": "halt"}})
    assert_guard_stop(
        run, result,
        "Kontingent ungemessen für worker: kein frischer Messwert "
        "(Profil: limits.run.unmeasured_quota = halt)",
    )
    assert worker.prompts == []


def test_codex_pending_with_halt_stops_before_the_call(
    tmp_path, monkeypatch,
):
    worker = codex_pending(tmp_path, monkeypatch)
    run = _booked_runner(tmp_path, {"worker": worker})
    result = run.start({}, limits={"run": {"unmeasured_quota": "halt"}})
    assert_guard_stop(run, result, UNMEASURED)
    assert worker.prompts == []


def test_codex_pending_with_run_starts_with_the_note(
    tmp_path, monkeypatch,
):
    worker = codex_pending(tmp_path, monkeypatch)
    review = MeasuringBooked(["PASS"])
    run = _booked_runner(tmp_path, {"worker": worker, "review": review})
    assert run.start({})["status"] == "finished"
    assert len(worker.prompts) == 1
    assert measured_rows(run)[0]["reason"].startswith(UNMEASURED)
