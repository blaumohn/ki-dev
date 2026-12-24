"""Grundlage für das Warten auf die Kontingent-Zurücksetzung
(ki-dev-ablauf-ws86.4.1): Wartezeit, Messung und Datensatz."""

from functools import partial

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
from ki_dev.runner import package, quota_wait
from ki_dev.runner.events import check_conformance
from ki_dev.runner.history import status_document
from ki_dev.runner.limits import (
    EMPTY_FLOW_SCHEMA,
    limit_reasons,
    quota_wait_s,
    reserve_reason,
    resolve,
)
from ki_dev.runner.meter import Meter
from ki_dev.runner.protocol import RUN_DOC
from ki_dev.runner.run_row import run_row
from tests.agent_session_factory import agent_session
from tests.test_runner_limits import runner
from tests.test_runner_status_wait import FakeClock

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


@pytest.mark.parametrize("name", ["quota_resets_at", "measured_at"])
def test_no_wait_without_a_time(name):
    measurement = dict(LOW)
    del measurement[name]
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


ENOUGH = {**LOW, "quota_left": 50.0}
UNMEASURED = {
    "role": "worker",
    "quota_left": None,
    "quota_unmeasured": True,
    "measured_at": RESETS + 60,
}
LOW_AGAIN = {
    **LOW, "measured_at": RESETS + 60, "quota_resets_at": RESETS + 660,
}
RESERVE = ("Kontingentreserve unterschritten für worker: 5 % < 10 % "
           "(Profil: limits.run.min_remaining_percent = 10)")


class _Waiting:
    """Lauf mit vorgegebenen Messungen und Ersatzuhr beim Warten."""

    def __init__(self, tmp_path, monkeypatch, on_sleep=lambda: None):
        self.tmp_path = tmp_path
        self.clock = FakeClock(on_sleep)
        self.clock.now = NOW
        monkeypatch.setattr(package, "wait_out", partial(
            quota_wait.wait_out,
            clock=self.clock.time, sleep=self.clock.sleep,
        ))
        self.measured = 0

    def runner(self, *measurements):
        run = runner(self.tmp_path)
        queue = list(measurements)

        def measure(*_args):
            if not queue:
                return None
            self.measured += 1
            return queue.pop(0)

        run.effects.measure = measure
        self.run = run
        return run

    def start(self, *measurements, **limits):
        limits = {"quota_wait_max_s": 3600, **limits}
        return self.runner(*measurements).start(
            {"source": "x", "bead_id": "x-1"}, limits={"run": limits},
        )

    def rows(self, region, event):
        return [
            row for row in self.run.store.load_events()
            if (row["region"], row["event"]) == (region, event)
        ]


def test_run_waits_past_the_reset_measures_again_and_calls(
    tmp_path, monkeypatch
):
    waiting = _Waiting(tmp_path, monkeypatch)
    result = waiting.start(LOW, ENOUGH)
    assert result["status"] == "finished"
    assert waiting.clock.sleeps == [660]
    assert waiting.clock.now == RESETS + 60
    assert waiting.measured == 2
    assert waiting.rows("operation", "start")
    record = waiting.run.store.load_record()
    assert record["quota_waited_s"] == 660
    assert record["quota_wait"] is None
    (halt,) = [
        row for row in waiting.rows("halt", "measured")
        if row["target"] == "quota_waiting"
    ]
    assert halt["reason"] == (
        f"{RESERVE}; warte bis 1970-01-12 13:57:40 (UTC)"
    )
    rows = waiting.run.store.load_events()
    assert check_conformance(waiting.run.flow, rows, RUN_DOC) == []


def test_unmeasured_after_wait_calls_with_note(tmp_path, monkeypatch):
    waiting = _Waiting(tmp_path, monkeypatch)
    assert waiting.start(LOW, UNMEASURED)["status"] == "finished"
    last = waiting.rows("operation", "measured")[-1]
    assert "Kontingent ungemessen" in last.get("reason", "")


def test_unmeasured_after_wait_halts(tmp_path, monkeypatch):
    waiting = _Waiting(tmp_path, monkeypatch)
    result = waiting.start(LOW, UNMEASURED, unmeasured_quota="halt")
    assert result["status"] == "stopped"
    assert "limits.run.unmeasured_quota = halt" in result["reason"]
    assert waiting.clock.sleeps == [660]
    assert waiting.rows("operation", "start") == []


@pytest.mark.parametrize(
    ("changed", "limits", "reason"),
    [
        ({}, {"quota_wait_max_s": 0}, RESERVE),
        ({"quota_resets_at": None}, {}, RESERVE),
        ({"calls": 6}, {}, f"{RESERVE}; Aufrufgrenze erreicht: 6 "
         "(Profil: limits.run.max_agent_calls = 6)"),
    ],
)
def test_run_halts_without_waiting(
    tmp_path, monkeypatch, changed, limits, reason
):
    waiting = _Waiting(tmp_path, monkeypatch)
    result = waiting.start({**LOW, **changed}, **limits)
    assert result["status"] == "stopped"
    assert result["reason"].startswith("Kontingentreserve")
    assert "Wartezeit" not in result["reason"]
    assert result["reason"] == reason
    assert waiting.clock.sleeps == []


def test_too_long_wait_halts_and_names_it(tmp_path, monkeypatch):
    waiting = _Waiting(tmp_path, monkeypatch)
    result = waiting.start(LOW, quota_wait_max_s=659)
    assert result["status"] == "stopped"
    assert result["reason"] == (
        f"{RESERVE}; Wartezeit 660 s überschreitet quota_wait_max_s "
        "(gewartet 0 s) (Profil: limits.run.quota_wait_max_s = 659)"
    )
    assert waiting.clock.sleeps == []


@pytest.mark.parametrize(
    ("maximum", "status", "sleeps"),
    [(1000, "stopped", [660]), (1320, "finished", [660, 660])],
)
def test_waits_add_up_to_the_maximum(
    tmp_path, monkeypatch, maximum, status, sleeps
):
    waiting = _Waiting(tmp_path, monkeypatch)
    result = waiting.start(LOW, LOW_AGAIN, quota_wait_max_s=maximum)
    assert result["status"] == status
    assert waiting.clock.sleeps == sleeps
    halts = [
        row for row in waiting.rows("halt", "measured")
        if row["target"] == "quota_waiting"
    ]
    assert len(halts) == len(sleeps)
    for row in halts:
        assert "für worker" in row["reason"]
        assert "warte bis 1970-01-12" in row["reason"]
    if status == "stopped":
        assert "(gewartet 660 s)" in result["reason"]


def test_status_and_overview_while_waiting(tmp_path, monkeypatch):
    seen = []

    def look():
        store = waiting.run.store
        seen.append((
            store.writer_active(),
            status_document(store), run_row(store),
        ))

    waiting = _Waiting(tmp_path, monkeypatch, look)
    waiting.start(LOW, ENOUGH)
    ((locked, document, row),) = seen
    assert locked
    assert document["status"] == "quota_waiting"
    assert "warte bis" in document["reason"]
    assert row["status"] == "quota_waiting"
    assert row["activity"] == "running"
    assert (row["halts"], row["halted_since"]) == (0, None)


def test_aborted_wait_is_resumed_with_a_new_measurement(
    tmp_path, monkeypatch
):
    def abort():
        raise KeyboardInterrupt

    waiting = _Waiting(tmp_path, monkeypatch, abort)
    with pytest.raises(KeyboardInterrupt):
        waiting.start(LOW)
    store = waiting.run.store
    assert store.load_record()["status"] == "quota_waiting"
    document = status_document(store)
    assert document["status"] == "aborted"
    assert "resume" in document["reason"]
    assert document["next"] == (
        f"ki-dev -f {waiting.run.flow.name} resume {store.run_id}"
    )
    assert run_row(store)["activity"] == "halted"

    waiting.measured = 0
    result = waiting.runner(ENOUGH).resume()
    assert result["status"] == "finished"
    assert waiting.measured == 1
    (resumed,) = waiting.rows("halt", "resume")
    assert (resumed["state"], resumed["target"]) == (
        "quota_waiting", "running",
    )
    record = store.load_record()
    assert record["quota_waited_s"] == 660
    assert record["quota_wait"] is None
