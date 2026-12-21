"""``session = "fresh"``: neue Sitzung je Aufruf."""

from __future__ import annotations

import json
import tomllib
from dataclasses import replace

import pytest

from ki_dev.adapter.executors import Effort
from ki_dev.adapter.executors.contract import (
    ContextMeasurement,
    ContextStatus,
    Measure,
    TurnResult,
    TurnStatus,
)
from ki_dev.adapter.executors.quota_contract import (
    QuotaMeasurement,
    QuotaStatus,
)
from ki_dev.adapter.mock import MockAnswers
from ki_dev.flow.model import FlowError, parse_flow
from ki_dev.run_store import RunStore
from ki_dev.runner.dispatch import Dispatch
from ki_dev.runner.handoff import Handoff
from ki_dev.runner.limits import limit_reasons, resolve
from ki_dev.runner.meter import Meter
from tests import test_claude_quota as quota_cli
from tests import test_runner_dispatch_budget as budget
from tests.agent_session_factory import agent_session
from tests.executor_specs import LOCAL, spec_for
from tests.test_runner_dispatch import FLOW, _answer

STATE = next(
    name
    for name, state in FLOW.states.items()
    if any(op.role == "worker" and op.turn for op in state.operations)
)
SPEC = replace(
    spec_for("claude-cli"), measures=frozenset({Measure.CONTEXT})
)


class Sessions:
    """Executor, der Sitzungen anlegt und ihren Kontext über der
    Grenze meldet."""

    name = "claude-cli"
    answer_schema_cached = False

    def __init__(self):
        self.requests = []
        self.created = 0

    def send_turn(self, request):
        self.requests.append(request.session_id)
        session = request.session_id
        if session is None:
            self.created += 1
            session = f"sess-{self.created}"
        answer = json.dumps(
            {"attempt": request.message.split()[-1], "event": "done"}
        )
        return TurnResult(
            TurnStatus.OK, 0, answer, "", (), 0.0, session_id=session
        )

    def measure_context(self, _session_id):
        return ContextMeasurement(ContextStatus.MEASURED, 10**9)


def _fresh_flow(name=STATE):
    """implement mit ``session = "fresh"`` am Zustand ``name``."""
    state = FLOW.states[name]
    operations = tuple(
        replace(op, session="fresh") for op in state.operations
    )
    return replace(
        FLOW,
        states={
            **FLOW.states,
            name: replace(state, operations=operations),
        },
    )


def _dispatch(tmp_path, flow, inner, spec=SPEC):
    store = RunStore(tmp_path, "fresh")
    role = agent_session(inner, None, "m", Effort.LOW, spec=spec)
    executors = {"worker": role}
    return Dispatch(
        flow,
        executors,
        render=lambda _: "Übergabe",
        read=lambda _h, _raw: ({}, "done"),
        workdir=tmp_path,
        store=store,
        meter=Meter(store, executors),
    )


def _call(dispatch, number):
    handoff = Handoff(
        STATE, f"fresh:{number}", {}, operation=f"op-{number:08d}"
    )
    measurement = dispatch.measure(handoff)
    dispatch(handoff)
    return handoff, measurement


@pytest.mark.parametrize(
    ("flow", "second"), [(_fresh_flow(), None), (FLOW, "sess-1")]
)
def test_second_call_session_and_context_limit(tmp_path, flow, second):
    inner = Sessions()
    dispatch = _dispatch(tmp_path, flow, inner)
    _call(dispatch, 1)
    _, measurement = _call(dispatch, 2)

    assert inner.requests == [None, second]
    assert inner.created == (2 if second is None else 1)
    reasons = limit_reasons(
        measurement,
        resolve({}, ["worker"], {}, {"type": "object"}, phases=1),
    )
    assert bool(reasons) is (second is not None)


def test_same_operation_continues_its_fresh_session(tmp_path):
    inner = Sessions()
    flow = _fresh_flow()
    handoff, _ = _call(_dispatch(tmp_path, flow, inner), 1)
    # neuer Prozess (resume): dieselbe Operation, dieselbe Sitzung
    again = _dispatch(tmp_path, flow, inner)
    assert again.measure(handoff)["context"] == 10**9
    again(handoff)

    assert inner.requests == [None, "sess-1"]
    assert again.executors["worker"].session_id is None


@pytest.mark.parametrize("fresh", [True, False])
def test_run_pauses_for_context_only_without_fresh(
    tmp_path, monkeypatch, fresh
):
    if fresh:
        monkeypatch.setattr(
            budget, "FLOW", _fresh_flow("implement.correction")
        )
    inner = Sessions()
    run = budget._booked_runner(
        tmp_path,
        {
            "worker": agent_session(
                inner, None, "m", Effort.LOW, spec=SPEC
            ),
            "review": MockAnswers(
                LOCAL, [_answer("fix"), _answer("PASS")]
            ),
        },
    )

    result = run.start({})

    if fresh:
        assert result["status"] == "finished"
        assert inner.requests == [None, None]
    else:
        assert result["status"] == "context_paused"
        assert "Kontextgrenze erreicht" in result["reason"]
        assert inner.requests == [None]


_SMALL = """
name = "small"
start = "work"
final = ["end"]

[vocabulary]
kinds = ["write", "final"]
events = ["done"]
operations = ["turn"]

[[state]]
id = "work"
kind = "write"
operation = [{ do = "turn", session = SESSION }]

[[state]]
id = "end"
kind = "final"

[[transition]]
source = "work"
event = "done"
target = "end"
"""


def _small(session):
    return parse_flow(tomllib.loads(_SMALL.replace("SESSION", session)))


def test_session_fresh_is_loaded():
    assert (
        _small('"fresh"').states["work"].operations[0].session
        == "fresh"
    )


@pytest.mark.parametrize("value", ['"other"', '""', "true", "7"])
def test_other_session_value_is_load_error(value):
    with pytest.raises(FlowError) as error:
        _small(value)
    message = str(error.value)
    assert "small.toml: state work: operation.0.session" in message


class Quota(Sessions):
    """Wie Claude: Messwert erst an einer Sitzung nach ihrem Turn."""

    def measure_quota(self, session_id):
        if session_id is None:
            return QuotaMeasurement(QuotaStatus.PENDING)
        self.measured.append(session_id)
        return QuotaMeasurement(
            QuotaStatus.MEASURED, used_percent=95.0, resets_at=1000
        )


def test_fresh_call_measures_quota_of_latest_session(tmp_path):
    inner = Quota()
    inner.measured = []
    spec = replace(
        SPEC, measures=frozenset({Measure.CONTEXT, Measure.QUOTA})
    )
    dispatch = _dispatch(tmp_path, _fresh_flow(), inner, spec)

    measurements = [_call(dispatch, number)[1] for number in (1, 2, 3)]

    assert inner.requests == [None, None, None]
    assert inner.measured == ["sess-1", "sess-2"]
    assert [m["context"] for m in measurements] == [None, None, None]
    assert [m["quota_left"] for m in measurements] == [None, 5.0, 5.0]
    reasons = limit_reasons(
        measurements[1],
        resolve({}, ["worker"], {}, {"type": "object"}, phases=1),
    )
    assert any("Kontingentreserve" in reason for reason in reasons)


def test_limit_failure_stops_the_new_session_of_another_role(tmp_path):
    """Nach einem Limitfehler mit Ablage (6700.1) hält die neue
    Sitzung einer anderen Rolle mit dem kontoweiten Wert."""
    cli = quota_cli.Cli(
        quota_cli.limit_failure(quota_cli.LIMIT, quota_cli.five_hour(1))
    )
    quota_cli.adapter(tmp_path, cli).send_turn(
        quota_cli.request(tmp_path)
    )
    spec = replace(SPEC, measures=frozenset({Measure.QUOTA}))
    review = agent_session(
        quota_cli.adapter(tmp_path, quota_cli.Cli()), None, "m",
        Effort.LOW, spec=spec,
    )
    store = RunStore(tmp_path, "r")
    measured = Meter(
        store, {"review": review}, clock=lambda: quota_cli.NOW
    )
    measurement = measured.measure("review")
    assert measurement["quota_age_s"] == 0
    limits = resolve(
        {"run": {"min_remaining_percent": 25}}, ["review"], {},
        {"type": "object"}, phases=1,
    )
    assert any(
        reason.startswith("Kontingentreserve unterschritten für review")
        for reason in limit_reasons(measurement, limits)
    )
