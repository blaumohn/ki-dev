"""Kontextgrenze einer Rolle: Pause, frische Sitzung, Häufung."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from ki_dev.adapter.executors import Effort
from ki_dev.adapter.executors.contract import Measure
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner.call_ledger import CallLedger
from ki_dev.runner.dispatch import Dispatch
from ki_dev.runner.handoff import Handoff
from ki_dev.runner.meter import Meter
from tests.agent_session_factory import agent_session
from tests.context_pause_helpers import (
    HUGE,
    SPEC,
    Transport,
    pause_record,
    pause_runner,
    pause_transports,
    raise_limit,
)
from tests.test_runner_dispatch import FLOW, _read
from tests.test_runner_fresh_session import STATE, _fresh_flow
from tests.test_runner_limits import MEASURED, _prepared


def test_pause_before_call_and_resume_in_fresh_sessions(tmp_path):
    roles = pause_transports(
        ["done", "done", "done"], ["fix", "fix", "PASS"]
    )
    worker, review = roles["worker"], roles["review"]
    worker.context["vorgabe"] = HUGE

    result = pause_runner(tmp_path, roles, given="vorgabe").start({})

    # Die Rollensitzung des Profils ist voll: schon der erste Aufruf
    # des Workers findet nicht statt.
    assert result["status"] == "context_paused"
    assert worker.requests == []
    assert pause_record(tmp_path)["pending"]["call_id"] is None

    # Auch mit höherer Grenze bleibt die Sitzung neu.
    result = pause_runner(tmp_path, roles, given="vorgabe").resume(
        prepare=raise_limit
    )

    assert result["status"] == "finished"
    assert worker.requests == [None, "worker-1", "worker-1"]
    assert review.requests == [None, "review-1", "review-1"]
    assert [p.split()[0] for p in worker.prompts] == [
        "renewed=True",
        "renewed=False",
        "renewed=False",
    ]


def test_pause_leaves_no_reservation(tmp_path):
    roles = pause_transports(["done"], ["fix"])
    roles["worker"].context["worker-1"] = HUGE
    ledgered = replace(
        SPEC, measures=frozenset({Measure.CONTEXT, Measure.CALLS})
    )

    result = pause_runner(tmp_path, roles, spec=ledgered).start({})

    assert result["status"] == "context_paused"
    assert pause_record(tmp_path)["pending"]["call_id"] is None
    # Gebucht sind nur die beiden Aufrufe vor der Pause.
    ledger = CallLedger(RunStore(tmp_path, "pause"))
    assert ledger.totals()["calls"] == 2


def test_pauses_count_per_role_across_processes(tmp_path):
    roles = pause_transports(
        ["done", "done", "done"], ["fix", "fix", "PASS"]
    )
    worker, review = roles["worker"], roles["review"]
    worker.context["worker-1"] = HUGE
    result = pause_runner(tmp_path, roles).start({})
    assert result["status"] == "context_paused"
    review.context["review-1"] = HUGE

    result = pause_runner(tmp_path, roles).resume()

    assert result["status"] == "context_paused"
    assert "für review" in result["reason"]
    pauses = pause_record(tmp_path)["context_pauses"]
    assert {role: p["count"] for role, p in pauses.items()} == {
        "worker": 1,
        "review": 1,
    }
    result = pause_runner(tmp_path, roles).resume()
    assert result["status"] == "finished"
    assert worker.requests == [None, None, "worker-2"]
    assert review.requests == [None, None, "review-2"]


def _overflowing(tmp_path, pauses=None):
    """Jede Sitzung ist voll; die ungültige Antwort wiederholt die
    Operation, und die Wiederholung misst die Sitzung."""
    roles = pause_transports(["invalid"] * 3 + ["done"], ["PASS"])
    roles["worker"].full = True
    limits = None
    if pauses is not None:
        limits = {"role": {"worker": {"max_context_pauses": pauses}}}
    flow = _fresh_flow(STATE)
    return (
        roles,
        flow,
        pause_runner(tmp_path, roles, flow).start({}, limits=limits),
    )


def test_third_overflow_stops_and_higher_limit_continues(tmp_path):
    roles = pause_transports(["invalid"] * 3 + ["done"], ["PASS"])
    worker = roles["worker"]
    worker.full = True
    result = pause_runner(tmp_path, roles).start({})
    for _ in range(2):
        assert result["status"] == "context_paused"
        result = pause_runner(tmp_path, roles).resume()

    assert result["status"] == "stopped"
    assert (
        "Pausen verbraucht: 2 von 2 "
        "(Profil: limits.role.worker.max_context_pauses = 2)"
    ) in result["reason"]
    assert worker.requests == [None, None, None]

    result = pause_runner(tmp_path, roles).resume(prepare=raise_limit)
    assert result["status"] == "finished"
    assert worker.requests[-1] == "worker-3"


def test_paused_fresh_operation_starts_a_new_session(tmp_path):
    roles, flow, result = _overflowing(tmp_path)
    assert result["status"] == "context_paused"

    pause_runner(tmp_path, roles, flow).resume(prepare=raise_limit)

    assert roles["worker"].requests[:2] == [None, None]
    assert roles["worker"].created == 2


def test_zero_pauses_stop_at_the_first_overflow(tmp_path):
    roles, _, result = _overflowing(tmp_path, pauses=0)
    assert result["status"] == "stopped"
    assert (
        "Pausen verbraucht: 0 von 0 "
        "(Profil: limits.role.worker.max_context_pauses = 0)"
    ) in result["reason"]
    assert roles["worker"].requests == [None]


def test_failed_first_call_repeats_the_assignment(tmp_path):
    roles = pause_transports(["crash", "done", "done"], ["fix", "PASS"])
    worker = roles["worker"]
    worker.context["vorgabe"] = HUGE
    pause_runner(tmp_path, roles, given="vorgabe").start({})
    result = pause_runner(tmp_path, roles, given="vorgabe").resume()
    assert result["status"] == "paused_interactive"

    pause_runner(tmp_path, roles, given="vorgabe").answer()

    assert worker.requests[:2] == [None, None]
    assert [p.split()[0] for p in worker.prompts[:2]] == [
        "renewed=True",
        "renewed=True",
    ]


@pytest.mark.parametrize(
    "extra",
    [{"quota_left": 8.0}, {"calls": 6}, {"gaps": ["Messung fehlt"]}],
)
def test_other_reason_stops_with_both(tmp_path, extra):
    run = _prepared(tmp_path)
    run._send(
        "measured", measurement={**MEASURED, "context": 85_000, **extra}
    )
    assert run.status == "stopped"
    assert run.model.halt_reason.startswith("Kontextgrenze")
    assert ";" in run.model.halt_reason
    assert run.model.context_pauses == {}


def test_missing_context_value_stops(tmp_path):
    run = _prepared(tmp_path)
    run._send(
        "measured",
        measurement={
            **MEASURED,
            "context": None,
            "gaps": ["Kontext fehlt"],
        },
    )
    assert run.status == "stopped"
    assert run.model.context_pauses == {}


def _dispatch(tmp_path, transport, measures, flow=FLOW, read=_read):
    store = RunStore(tmp_path, "pause")
    role = agent_session(
        transport,
        "worker-1",
        "m",
        Effort.LOW,
        spec=replace(SPEC, measures=measures),
    )
    executors = {"worker": role}
    return Dispatch(
        flow,
        executors,
        render=lambda _: "Übergabe",
        read=read,
        workdir=tmp_path,
        store=store,
        meter=Meter(store, executors),
    )


RENEWED = Handoff(
    STATE,
    "pause:2",
    {},
    operation="op-00000002",
    renewals={"worker": "op-00000002-1"},
)


CORRECTION = next(
    s.id for s in FLOW.states.values() if s.kind == "correction"
)


def _handoff(state, number, renewal=None):
    return Handoff(
        state,
        f"pause:{number}",
        {},
        operation=f"op-{number:08d}",
        renewals={} if renewal is None else {"worker": renewal},
    )


def _quota_dispatch(tmp_path):
    """Der Zustand ``STATE`` ist ``fresh``, die Korrektur nutzt die
    Rollensitzung ``worker-1``; neue Sitzungen folgen ab Nummer 2."""
    transport = Transport("worker", "done", "done", "done")
    transport.created = 1
    dispatch = _dispatch(
        tmp_path,
        transport,
        frozenset({Measure.CONTEXT, Measure.QUOTA}),
        _fresh_flow(STATE),
        read=lambda _handoff, _answer: ({}, "done"),
    )
    return dispatch, transport


FIRST = "op-00000009-1"


@pytest.mark.parametrize(
    ("calls", "expected"),
    [
        # noch keine Antwort: die Rollensitzung
        ([], "worker-1"),
        # die Rollensitzung antwortet nach der eigenen
        ([(STATE, 2), (CORRECTION, 5)], "worker-1"),
        # die erneuerte antwortet nach einer jüngeren eigenen
        (
            [(CORRECTION, 9, FIRST), (STATE, 10, FIRST),
             (CORRECTION, 12, FIRST)],
            "worker-2",
        ),
        # die eigene antwortet nach der erneuerten
        ([(CORRECTION, 9, FIRST), (STATE, 10, FIRST)], "worker-3"),
    ],
)
def test_quota_measures_the_last_session_that_answered(
    tmp_path, calls, expected
):
    dispatch, transport = _quota_dispatch(tmp_path)
    for call in calls:
        dispatch(_handoff(*call))

    dispatch.measure(_handoff(CORRECTION, 13, "op-00000013-2"))

    assert transport.quota_asked == [expected]


@pytest.mark.parametrize(
    ("record", "error"),
    [
        ({"executor": "codex-cli", "session_id": "fremd"}, None),
        ({"executor": SPEC.name}, RunStoreError),
    ],
)
def test_quota_falls_back_only_for_another_executor(
    tmp_path, record, error
):
    dispatch, transport = _quota_dispatch(tmp_path)
    path = dispatch.store.run_dir / "sessions" / "answered"
    path.mkdir(parents=True)
    (path / "worker.json").write_text(json.dumps(record))
    renewed = _handoff(CORRECTION, 13, "op-00000013-1")

    if error is None:
        dispatch.measure(renewed)
        assert transport.quota_asked == ["worker-1"]
    else:
        with pytest.raises(error, match="Sitzungsnachweis"):
            dispatch.measure(renewed)


def test_session_record_of_another_executor_is_refused(tmp_path):
    transport = Transport("worker", "done")
    dispatch = _dispatch(tmp_path, transport, SPEC.measures)
    path = dispatch.store.run_dir / "sessions" / "renewed" / "worker"
    path.mkdir(parents=True)
    (path / "op-00000002-1.json").write_text(
        json.dumps({"executor": "codex-cli", "session_id": "fremd"})
    )
    with pytest.raises(RunStoreError, match="Sitzungsnachweis"):
        dispatch(RENEWED)
    assert transport.requests == []
