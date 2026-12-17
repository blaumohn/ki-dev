"""Texte an den Boten gehen nur mit, wenn ein Bote überbringt.

Drei Texte richten sich an den Menschen als Überbringer: die
Folgeschritte (``next_steps``), der feste Text ``human_note`` und der
Satz am Ende von ``answer_done``. Eine Übergabe an einen
Agenten-Executor (``relay=False``) enthält keinen davon; beim Adapter
manual (``relay=True``) stehen sie, soweit der Kontext sie deklariert.
"""

from __future__ import annotations

import io
from types import SimpleNamespace

import pytest

from ki_dev.adapter.manual import Console, Inbox, ManualRelay
from ki_dev.adapter.registry import executor_specs
from ki_dev.flow.model import Flow, Turn, load_flow
from ki_dev.flow.templates import text
from ki_dev.handoff.turn import hand_over
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.context.guidelines import GuidelineSection
from ki_dev.ops.context.turn_input import TurnInput
from ki_dev.review_decision import ReviewVerdict
from ki_dev.run_store import RunStoreError
from ki_dev.runner.call_schema import role_of
from ki_dev.runner.recipient import relayed
from tests.source_helpers import TRANSCRIPTS, verbatim_sources
from tests.turn_helpers import TEST_CHECKS

FLOWS = ("map", "graph", "materialize", "investigate", "implement")
"""Mitgelieferte Abläufe mit Rollenübergaben."""

HUMAN_NOTE = text("turns", "human-note")
RELAY_SENTENCE = text("turns", "relay-answer")
NEXT_STEPS = "Hinweis für den Menschen: Zustand "
ISSUE = BeadInput(
    id="x-1", title="Kurz", description="A", design="D",
    acceptance_criteria="1. [error] F",
    source_refs=["a.md#L1-L2"],
)


SPECS = executor_specs()


def _console(_tmp_path) -> ManualRelay:
    transport = Console(lambda _text: None, lambda: io.BytesIO(b""))
    return ManualRelay(transport, "worker", SPECS["manual"])


def _inbox(tmp_path) -> ManualRelay:
    return ManualRelay(
        Inbox(tmp_path / "inbox"), "worker", SPECS["inbox"]
    )


RELAYS = pytest.mark.parametrize(
    "make_relay", [_console, _inbox], ids=["console", "inbox"]
)


def _role_turns(flow: Flow) -> list[tuple[str, Turn]]:
    """Jede Übergabe an eine Rolle mit ihrem Zustand: die der
    Zustandsoperation und die der Kante (Zustand: ihr Ziel)."""
    turns = [
        (name, operation.turn)
        for name, state in flow.states.items()
        for operation in state.operations
        if operation.turn is not None and operation.role is not None
    ]
    turns += [
        (transition.target, transition.turn)
        for transition in flow.transitions
        if transition.turn is not None
        and role_of(flow, transition.target) is not None
    ]
    return turns


CASES = [
    pytest.param(name, state, turn, id=f"{name}:{state}:{turn.key}")
    for name in FLOWS
    for state, turn in _role_turns(load_flow(name))
]


def _render(
    flow: Flow, state: str, turn: Turn, *, relay: bool
) -> str:
    subject = TurnInput(
        ISSUE,
        flow,
        state,
        relay=relay, subagents_locked=False,
        checks=TEST_CHECKS,
        sources=verbatim_sources(ISSUE, TRANSCRIPTS),
        guidelines=(GuidelineSection("q.yaml", "regel", "Regel"),),
        feedback="Rückmeldung",
        feedback_limit=1000,
        decision_text="Entscheidung",
        decision_state="halt",
        review_detail_limit=2000,
        finding="Befund",
        verdict=ReviewVerdict("PASS", "Grund", None),
    )
    return hand_over(flow, turn, subject)


def _declares_answer_done(flow: Flow, turn: Turn) -> bool:
    source = text(flow.templates, turn.template, flow.root)
    return "${answer_done}" in source or "${relay_answer}" in source


def test_cases_cover_every_flow_and_both_kinds_of_turn():
    states = {case.values[0] for case in CASES}
    assert states == set(FLOWS)
    assert len(CASES) >= 20
    contexts = {c for case in CASES for c in case.values[2].context}
    assert {"next_steps", "human_note"} <= contexts


@pytest.mark.parametrize(("name", "state", "turn"), CASES)
def test_agent_handoff_has_no_text_for_the_messenger(name, state, turn):
    flow = load_flow(name)
    rendered = _render(flow, state, turn, relay=False)
    assert NEXT_STEPS not in rendered
    assert "Folgeschritte" not in rendered
    assert HUMAN_NOTE not in rendered
    assert RELAY_SENTENCE not in rendered


@pytest.mark.parametrize(("name", "state", "turn"), CASES)
def test_relayed_handoff_has_the_declared_texts(name, state, turn):
    flow = load_flow(name)
    rendered = _render(flow, state, turn, relay=True)
    assert (NEXT_STEPS in rendered) == ("next_steps" in turn.context)
    assert (HUMAN_NOTE in rendered) == ("human_note" in turn.context)
    assert (RELAY_SENTENCE in rendered) == _declares_answer_done(
        flow, turn
    )


def test_relay_adds_only_the_texts_for_the_messenger():
    """Mit und ohne Bote unterscheidet sich die Übergabe nur um die
    drei Texte; der Satz folgt in derselben Zeile."""
    flow = load_flow("implement")
    state, turn = next(
        (state, turn)
        for state, turn in _role_turns(flow)
        if "human_note" in turn.context
        and "next_steps" in turn.context
        and _declares_answer_done(flow, turn)
    )
    agent = _render(flow, state, turn, relay=False)
    relay = _render(flow, state, turn, relay=True)
    assert agent in relay.replace(f" {RELAY_SENTENCE}", "")
    assert f" {RELAY_SENTENCE}\n" in relay or relay.endswith(
        f" {RELAY_SENTENCE}"
    )
    assert len(relay) > len(agent)


@RELAYS
def test_state_without_role_keeps_next_steps(make_relay, tmp_path):
    """Die Entscheidung des Menschen hat keine Rolle: der Mensch ist
    der Bote."""
    flow = load_flow("implement")
    decisions = [
        (name, operation.turn)
        for name, state in flow.states.items()
        for operation in state.operations
        if operation.turn is not None and operation.role is None
    ]
    assert decisions
    for state, turn in decisions:
        assert "next_steps" in turn.context
        assert NEXT_STEPS in _render(flow, state, turn, relay=True)
        assert relayed({None: make_relay(tmp_path)}, flow, state)


# --- Bestimmung des Überbringers --------------------------------------


def _agent() -> SimpleNamespace:
    return SimpleNamespace(ask=lambda _request: "")


def _role_state(flow: Flow) -> tuple[str, str]:
    for state, _turn in _role_turns(flow):
        role = role_of(flow, state)
        if role is not None:
            return state, role
    raise AssertionError("keine Rollenübergabe")


@RELAYS
def test_relayed_is_true_only_for_the_manual_adapter(
    make_relay, tmp_path
):
    flow = load_flow("implement")
    state, role = _role_state(flow)
    assert relayed({role: make_relay(tmp_path)}, flow, state) is True
    assert relayed({role: _agent()}, flow, state) is False


def test_relayed_names_state_and_role_when_role_has_no_executor(
    tmp_path,
):
    flow = load_flow("implement")
    state, role = _role_state(flow)
    with pytest.raises(RunStoreError) as raised:
        relayed({None: _inbox(tmp_path)}, flow, state)
    assert f"{state}: kein Executor für die Rolle {role}" in str(
        raised.value
    )

