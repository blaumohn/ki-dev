"""Übergabe an die nach einer Pause neue Sitzung (echtes Rendering)."""

from __future__ import annotations

import tomllib
from dataclasses import replace
from functools import partial

import pytest

from ki_dev.adapter.executors import Effort
from ki_dev.flow.model import FlowError, load_flow, parse_flow
from ki_dev.flow.templates import text
from ki_dev.handoff.executor_text import handoff_text
from ki_dev.handoff.rendering import InputMissingError, Rendering
from ki_dev.handoff.turn import bind_package
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.context.checks import CheckList
from ki_dev.ops.context.guidelines import GuidelineSection
from ki_dev.run_store import RunStore
from ki_dev.runner.dispatch import Dispatch
from ki_dev.runner.handoff import Handoff
from tests.agent_session_factory import agent_session
from tests.context_pause_helpers import SPEC, Transport
from tests.source_helpers import TRANSCRIPTS, verbatim_sources
from tests.test_runner_dispatch import _read

_SMALL = """
name = "small"
templates = "review"
start = "work"
final = ["end"]

[roles.worker]
beads = "read"
worktree = "write"

[roles.review]
beads = "read"
worktree = "read"

[vocabulary]
kinds = ["write", "final"]
events = ["done"]
operations = ["turn"]

[[state]]
id = "work"
kind = "write"

[[state.operation]]
do = "turn"
role = "worker"
template = "role-implement"
assignment = X

[[state]]
id = "other"
kind = "write"

[[state.operation]]
do = "turn"
role = "review"
template = "role-implement"

[[state]]
id = "end"
kind = "final"

[[transition]]
source = "work"
event = "done"
target = "other"

[[transition]]
source = "other"
event = "done"
target = "end"
"""
PREAMBLE = text("turns", "renewed-session")
OBJECTION = "Offener Einwand (fix, CHANGES, "
DATA = {
    "verdict": {
        "event": "fix",
        "detail": "Feld fehlt",
        "requirement_ref": "AK1",
    },
    "facts": {"full_checks": True},
    "report": {
        "started_at": "2026-01-01T00:00:00+00:00",
        "commands": [],
        "valid": True,
        "artifact": "bericht.json",
    },
}
GUIDED = []


def _guidelines(turn, _issue):
    GUIDED.append(turn.template)
    return (
        GuidelineSection("regeln.yaml", "a", f"Regel {turn.template}"),
    )


def _rendering(flow):
    issue = BeadInput(
        id="x-1",
        title="Titel",
        description="Beschreibung",
        design="Entwurf",
        acceptance_criteria="1. Kriterium\n2. [error] Fehlerfall",
        source_refs=["bd:x-0"],
        model_tier="mittel",
    )
    return Rendering(
        lambda: issue,
        flow,
        bind_package(flow),
        _guidelines,
        checks=CheckList("Profil", ()),
        resolve_sources=verbatim_sources,
    )


def _text(flow, state, path=(), data=DATA, renewed=True):
    return _rendering(flow).text(
        state,
        data,
        path,
        "lauf:7",
        guards=frozenset(),
        relay=False,
        subagents_locked=False, transcripts=TRANSCRIPTS,
        renewed=renewed,
    )


def _kind(flow, kind):
    return next(s.id for s in flow.states.values() if s.kind == kind)


def _again(flow):
    return next(
        t
        for t in flow.transitions
        if t.turn is not None and t.turn.template.startswith("again-")
    )


@pytest.mark.parametrize("name", ["implement", "materialize"])
def test_correction_gets_preamble_assignment_and_round(name):
    flow = load_flow(name)
    state = _kind(flow, "correction")
    result = _text(flow, state)
    plain = _text(flow, state, renewed=False)

    assert result.startswith(PREAMBLE)
    assert f"Regel role-{name}" in result
    assert result.index(f"Regel role-{name}") < result.index(OBJECTION)
    assert result.index(OBJECTION) < result.index(plain.rstrip("\n"))
    assert "Feld fehlt" in plain
    assert PREAMBLE not in plain


@pytest.mark.parametrize("name", ["implement", "materialize"])
def test_review_after_correction_gets_assignment_and_recheck(name):
    flow = load_flow(name)
    edge = _again(flow)
    state = _kind(flow, "review")
    result = _text(flow, state, (edge,))
    plain = _text(flow, state, (edge,), renewed=False)

    assert result.startswith(PREAMBLE)
    assert f"Regel review-{name}" in result
    assert result.index(OBJECTION) < result.index("Erneute Prüfung")
    assert result.endswith(plain.rstrip(chr(10)))


@pytest.mark.parametrize("kind", ["write", "review"])
def test_round_that_is_the_assignment_appears_once(kind):
    flow = load_flow("implement")
    state = _kind(flow, kind)
    data = {k: v for k, v in DATA.items() if k != "verdict"}
    result = _text(flow, state, data=data)
    plain = _text(flow, state, data=data, renewed=False)

    assert result == f"{PREAMBLE}\n\n{plain.rstrip(chr(10))}"


def test_missing_input_of_the_assignment_stops_before_the_call(
    tmp_path,
):
    flow = load_flow("implement")
    write = _kind(flow, "write")
    operations = tuple(
        replace(op, inputs=(("zusatz", "preflight"),))
        for op in flow.states[write].operations
    )
    flow = replace(
        flow,
        states={
            **flow.states,
            write: replace(flow.states[write], operations=operations),
        },
    )
    rendering = _rendering(flow)
    transport = Transport("worker", "done")
    store = RunStore(tmp_path, "pause")
    dispatch = Dispatch(
        flow,
        {
            "worker": agent_session(
                transport, None, "m", Effort.LOW, spec=SPEC
            )
        },
        render=lambda h: rendering.text(
            h.state, h.data, h.path, h.attempt, guards=h.guards,
            relay=False, subagents_locked=False,
            transcripts=TRANSCRIPTS, renewed=h.renewed,
        ),
        read=_read,
        workdir=tmp_path,
        store=store,
    )
    handoff = Handoff(
        _kind(flow, "correction"),
        "lauf:7",
        DATA,
        operation="op-00000002",
        renewals={"worker": "op-00000002-1"},
    )

    with pytest.raises(InputMissingError, match="zusatz.*preflight"):
        dispatch(handoff)
    assert transport.requests == []


def test_dispatch_sends_the_assignment_to_the_renewed_session(
    tmp_path,
):
    flow = load_flow("implement")
    transport = Transport("worker", "done", "done")
    executors = {
        "worker": agent_session(
            transport, None, "m", Effort.LOW, spec=SPEC
        )
    }
    store = RunStore(tmp_path, "pause")
    dispatch = Dispatch(
        flow,
        executors,
        render=partial(
            handoff_text, _rendering(flow), executors, flow, store,
            container=False,
        ),
        read=lambda _handoff, _answer: ({}, "done"),
        workdir=tmp_path,
        store=store,
    )
    handoff = Handoff(
        _kind(flow, "correction"),
        "lauf:7",
        DATA,
        operation="op-00000002",
        renewals={"worker": "op-00000002-1"},
    )

    dispatch(handoff)
    dispatch(replace(handoff, operation="op-00000003"))

    first, second = transport.prompts
    assert transport.requests == [None, "worker-1"]
    assert first.startswith(PREAMBLE)
    assert "Regel role-implement" in first
    assert PREAMBLE not in second
    assert "Regel role-implement" not in second


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ('"nirgends"', "assignment"),
        ('"end"', "assignment: end hat keine Übergabe"),
        ('"work"', "assignment: work verweist selbst"),
        (
            '"other"',
            "state work: operation.0.assignment: other hat keine "
            "Übergabe derselben Rolle",
        ),
        ("5", "assignment"),
    ],
)
def test_invalid_assignment_is_a_load_error(value, message):
    raw = tomllib.loads(_SMALL.replace("X", value))
    with pytest.raises(FlowError, match=message):
        parse_flow(raw)
