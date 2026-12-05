"""Grundlage für das Warten auf die Kontingent-Zurücksetzung
(ki-dev-ablauf-ws86.4.1): Wartezeit, Messung und Datensatz."""

import pytest

from ki_dev.adapter.executors.claude_cli import ClaudeCliAdapter
from ki_dev.adapter.executors.claude_quota import store_quota
from ki_dev.adapter.executors.contract import (
    Effort,
    ExecutorSpec,
    Measure,
)
from ki_dev.flow.binding import BindingError
from ki_dev.run_store import RunStore
from ki_dev.runner.limits import (
    EMPTY_FLOW_SCHEMA,
    limit_reasons,
    quota_wait_s,
    reserve_reason,
    resolve,
)
from ki_dev.runner.meter import Meter
from tests.agent_session_factory import agent_session
from tests.test_runner_limits import runner

NOW = 1_000_000
RESETS = NOW + 600
LOW = {
    "role": "worker",
    "quota_left": 5.0,
    "quota_resets_at": RESETS,
    "measured_at": NOW,
}


def _limits(**run):
    given = {"run": {"quota_wait_max_s": 3600, **run}}
    return resolve(given, ["worker"], {}, EMPTY_FLOW_SCHEMA, phases=1)


def test_reserve_reason_is_the_reason_among_the_limits():
    reason = reserve_reason(LOW, _limits())
    assert reason.startswith("Kontingentreserve unterschritten")
    assert limit_reasons(LOW, _limits()) == [reason]
    for left in (10.0, None):
        changed = {**LOW, "quota_left": left}
        assert reserve_reason(changed, _limits()) is None
    unmeasured = {**LOW, "quota_unmeasured": True}
    assert reserve_reason(unmeasured, _limits()) is None


@pytest.mark.parametrize(
    ("changed", "maximum", "waited", "expected"),
    [
        ({}, 3600, 0, 660),
        ({}, 660, 0, 660),
        ({}, 1000, 340, 660),
        ({"measured_at": NOW + 100}, 3600, 0, 560),
        # Zurücksetzung samt Zuschlag liegt vor der Messzeit
        ({"quota_resets_at": NOW - 600}, 3600, 0, 0),
    ],
)
def test_wait_reaches_past_the_reset(
    changed, maximum, waited, expected
):
    limits = _limits(quota_wait_max_s=maximum)
    assert quota_wait_s({**LOW, **changed}, limits, waited) == expected


@pytest.mark.parametrize(
    ("changed", "maximum", "waited"),
    [
        ({"quota_left": 50.0}, 3600, 0),
        ({"quota_unmeasured": True}, 3600, 0),
        ({"context": 10**9}, 3600, 0),
        ({"gaps": ["Nachweis fehlt"]}, 3600, 0),
        ({"quota_resets_at": None}, 3600, 0),
        ({}, 659, 0),
        ({}, 1000, 341),
        ({}, 0, 0),
        ({"quota_resets_at": NOW - 600}, 0, 0),
    ],
)
def test_no_wait(changed, maximum, waited):
    limits = _limits(quota_wait_max_s=maximum)
    assert quota_wait_s({**LOW, **changed}, limits, waited) is None


def test_no_wait_without_a_reset_time():
    measurement = dict(LOW)
    del measurement["quota_resets_at"]
    assert quota_wait_s(measurement, _limits(), 0) is None


@pytest.mark.parametrize("session", ["session-1", "session-other"])
def test_real_meter_reports_reset_and_measure_time(tmp_path, session):
    """Eigener Wert der Sitzung (MEASURED) und kontoweiter Wert einer
    anderen Sitzung (ACCOUNT) aus der echten Kontingentablage."""
    quota_dir = tmp_path / "quota"
    store_quota(quota_dir / "session-1.json", (95.0, RESETS), NOW - 30)
    adapter = ClaudeCliAdapter(
        executable="fake-claude", quota_dir=quota_dir,
        clock=lambda: NOW, environ={},
    )
    spec = ExecutorSpec(
        "claude", "claude-cli", frozenset({Measure.QUOTA})
    )
    worker = agent_session(
        adapter, session, "model", Effort.LOW, spec=spec
    )
    meter = Meter(
        RunStore(tmp_path, "m"), {"worker": worker}, lambda: NOW + 0.7
    )
    measured = meter.measure("worker")
    assert measured["quota_resets_at"] == RESETS
    assert measured["measured_at"] == NOW
    assert ("quota_age_s" in measured) == (session == "session-other")
    assert quota_wait_s(measured, _limits(), 0) == 660


def _stored_run(tmp_path):
    run = runner(tmp_path)
    run.start({"source": "x"})
    return run.store, run.store.load_record()


def test_new_run_saves_empty_wait_fields(tmp_path):
    _, record = _stored_run(tmp_path)
    assert record["quota_waited_s"] == 0
    assert record["quota_wait"] is None


def test_old_record_loads_without_waiting(tmp_path):
    store, record = _stored_run(tmp_path)
    del record["quota_waited_s"], record["quota_wait"]
    del record["limits"]["run"]["quota_wait_max_s"]
    store.save_record(record)
    again = runner(tmp_path)
    again.resume()
    assert again.model.quota_waited_s == 0
    assert again.model.quota_wait is None
    assert again.model.limits["run"]["quota_wait_max_s"] == 0


def test_stored_wait_survives_resume(tmp_path):
    store, record = _stored_run(tmp_path)
    wait = {"role": "worker", "until": RESETS}
    record.update(quota_waited_s=660, quota_wait=wait)
    store.save_record(record)
    again = runner(tmp_path)
    again.resume()
    assert again.model.quota_waited_s == 660
    assert again.model.quota_wait == wait


@pytest.mark.parametrize(
    ("name", "value", "path"),
    [
        ("quota_waited_s", -4711, "record.quota_waited_s"),
        ("quota_waited_s", 47.11, "record.quota_waited_s"),
        ("quota_waited_s", "geheim", "record.quota_waited_s"),
        ("quota_waited_s", None, "record.quota_waited_s"),
        ("quota_wait", "geheim", "record.quota_wait"),
        ("quota_wait", {"role": "geheim"}, "record.quota_wait"),
        (
            "quota_wait", {"role": "", "until": 4711},
            "record.quota_wait.role",
        ),
        (
            "quota_wait", {"role": 4711, "until": 1},
            "record.quota_wait.role",
        ),
        (
            "quota_wait", {"role": "worker", "until": "geheim"},
            "record.quota_wait.until",
        ),
    ],
)
def test_invalid_wait_field_names_path_not_value(
    tmp_path, name, value, path
):
    store, record = _stored_run(tmp_path)
    store.save_record({**record, name: value})
    with pytest.raises(BindingError) as error:
        runner(tmp_path).resume()
    message = str(error.value)
    assert message.startswith(f"{path}:")
    for secret in ("4711", "47.11", "geheim"):
        assert secret not in message
