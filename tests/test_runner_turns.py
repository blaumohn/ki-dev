"""Übergaben aus der Deklaration (ki-dev-ablauf-qu7.2).

Der Ausführer rendert jede Übergabe aus Vorlage und Kontext des
Ablaufs; run und step nutzen dieselbe Funktion. ``runner/turns.py``
kennt keinen Ablauf.
"""

from __future__ import annotations

import ast
from dataclasses import replace
from pathlib import Path

import pytest

from ki_dev.adapter.mock import MockAnswers
from ki_dev.flow.model import FlowError, parse_flow
from ki_dev.flow.review_flow import load_review_flow
from ki_dev.handoff import turn as step_turn
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.context.blocks import BLOCKS, state_turn
from ki_dev.ops.context.guidelines import GuidelineSection
from ki_dev.ops.context.turn_input import TurnInput
from ki_dev.runner import turns
from ki_dev.runner.turns import Plug, bind_turns, render_turn
from tests.executor_specs import LOCAL
from tests.test_runner_dispatch import _answer
from tests.test_runner_dispatch_budget import Booked, _booked_runner
from tests.turn_helpers import TEST_CHECKS, render_handoff

TURNS = Path(turns.__file__)
FLOW = load_review_flow("implement")
MAP = load_review_flow("map")
REVIEW_FLOWS = tuple(
    load_review_flow(name).flow
    for name in ("map", "graph", "materialize", "implement")
)


def _issue() -> BeadInput:
    return BeadInput(
        id="x-1",
        title="Titel",
        description="Beschreibung",
        design="Design",
        acceptance_criteria="1. [error] a",
        source_refs=["a.md"],
    )


def test_run_and_step_bind_the_very_same_render_function():
    assert step_turn.render_turn is turns.render_turn


def test_run_and_step_render_through_the_same_function(
    tmp_path, monkeypatch
):
    """Dispatch und step rendern dieselben deklarierten Übergaben."""
    seen: list[str] = []
    original = turns.render_turn

    def spy(flow, turn, subject, plug):
        seen.append(subject.state)
        return original(flow, turn, subject, plug)

    monkeypatch.setattr(step_turn, "render_turn", spy)
    worker = Booked(["done"])
    review = MockAnswers(LOCAL, [_answer("PASS")])
    run = _booked_runner(tmp_path, {"worker": worker, "review": review})
    run.turns = replace(
        run.turns,
        render=lambda h: render_handoff(_issue(), h.state, flow=FLOW,
            relay=True,
        ),
    )
    run.effects.turns = run.turns
    result = run.start({})
    assert result["status"] == "finished", result.get("reason")
    assert render_handoff(_issue(), "implement", flow=FLOW, relay=True)
    assert seen == ["implement", "implement.review", "implement"]
    assert worker.prompts[0] == render_handoff(
        _issue(), "implement", flow=FLOW,
        relay=True,
    )
    assert review.prompts[0] == render_handoff(
        _issue(), "implement.review", flow=FLOW,
        relay=True,
    )


def test_every_turn_operation_names_a_template():
    for flow in REVIEW_FLOWS:
        names = {"turn", "ask", "work", "review"}
        for state in flow.states.values():
            for operation in state.operations:
                if operation.do in names:
                    assert operation.template, (flow.name, state.id)


def test_operation_without_template_is_rejected_at_bind():
    state = FLOW.flow.state("implement")
    operation, = state.operations
    state = replace(
        state, operations=(replace(operation, template=None),)
    )
    flow = replace(
        FLOW.flow, states={**FLOW.flow.states, state.id: state}
    )
    with pytest.raises(FlowError, match="turn ohne Vorlage"):
        bind_turns(flow, step_turn.PLUG, ("turn",))


def test_missing_field_is_named_extra_field_is_allowed():
    """Ein Satz Felder dient mehreren Abläufen: zusätzliche Felder
    sind erlaubt, fehlende nicht."""
    fields = dict(step_turn.FIELDS)
    fields["orakel"] = lambda _turn: ""
    flow = FLOW.flow
    bind_turns(flow, Plug(fields, BLOCKS), ("turn",))
    del fields["bead"]
    with pytest.raises(FlowError, match="Aufrufer: bead"):
        bind_turns(flow, Plug(fields, BLOCKS), ("turn",))


def test_extra_block_is_allowed_missing_block_is_named():
    """Ein Satz Bausteine dient mehreren Abläufen."""
    blocks = {**BLOCKS, "orakel": lambda _turn: []}
    step_turn.bind_flow(FLOW.flow)
    bind_turns(FLOW.flow, Plug(step_turn.FIELDS, blocks), ("turn",))
    del blocks["criteria"]
    with pytest.raises(FlowError, match="Aufrufer: criteria"):
        bind_turns(FLOW.flow, Plug(step_turn.FIELDS, blocks), ("turn",))


def test_any_flow_uses_the_shared_blocks_without_step():
    """Parametrisierte Übergaben sind Gerüst: ein Ablauf ohne
    Review-Muster deklariert Vorlage und gemeinsame Bausteine und
    rendert ohne step-Code."""
    flow = parse_flow(
        {
            "name": "notiz",
            "templates": "review",
            "start": "schreiben",
            "final": ["fertig"],
            "roles": {"worker": {"beads": "none", "worktree": "write"}},
            "vocabulary": {
                "kinds": ["write", "final"],
                "events": ["done"],
                "operations": ["turn"],
                "context": ["parent_sections", "criteria", "attempt"],
            },
            "state": [
                {
                    "id": "schreiben",
                    "kind": "write",
                    "operation": [
                        {
                            "do": "turn",
                            "template": "role-implement",
                            "role": "worker",
                            "context": [
                                {"use": "parent_sections"},
                                {"use": "criteria"},
                                {"use": "attempt"},
                            ],
                        }
                    ],
                },
                {"id": "fertig", "kind": "final"},
            ],
            "transition": [
                {
                    "source": "schreiben",
                    "event": "done",
                    "target": "fertig",
                }
            ],
        }
    )
    plug = Plug(step_turn.FIELDS, BLOCKS)
    bind_turns(flow, plug, ("turn",))
    issue = replace(
        _issue(),
        acceptance_criteria="1. a\n2. b",
        parent_context=(("e-1", "Ziel des Epics"),),
    )
    subject = TurnInput(
        issue, flow, "schreiben", relay=True,
        subagents_locked=False, attempt="n:1"
    )
    text = render_turn(
        flow, state_turn(flow, "schreiben"), subject, plug
    ).text()
    assert "Ziel des Epics" in text
    assert "requirement_ref: AC1, AC2" in text
    assert text.splitlines()[-1].startswith("Versuch: n:1 ")


def test_declared_blocks_and_fields_match_for_review_flows():
    for flow in REVIEW_FLOWS:
        step_turn.bind_flow(flow)


def test_turns_knows_no_flow():
    """Keine Zustands-, Phasen-, Ereignis- oder Vorlagennamen und
    kein Import des Planungsablaufs im Ausführer der Übergaben."""
    tree = ast.parse(TURNS.read_text(encoding="utf-8"))
    imports = {
        node.module
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module
    }
    assert "ki_dev.flow.review_flow" not in imports
    assert not {
        name
        for name in imports
        if name.startswith(("ki_dev.handoff", "ki_dev.ops"))
    }
    names: set[str] = set()
    for flow in REVIEW_FLOWS:
        names |= set(flow.states)
        names |= set(flow.vocabulary.events)
        names |= set(flow.vocabulary.operations)
        names |= {s.partition(".")[0] for s in flow.states}
        names |= {
            operation.template
            for state in flow.states.values()
            for operation in state.operations
            if operation.template
        }
        names |= {t.turn.template for t in flow.transitions if t.turn}
    docstrings = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(
            node, ast.Module | ast.ClassDef | ast.FunctionDef
        )
        and node.body
        and isinstance(node.body[0], ast.Expr)
    }
    literals = {
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docstrings
    }
    assert literals & names == set()


def test_declared_edge_turn_wins_over_the_state_operation():
    """Die Kante nach einer Korrektur bestimmt die Folgenachricht."""
    edge = MAP.flow.candidates("map.correction", "done")[0]
    assert edge.turn is not None
    assert edge.turn.template == "again-map"
    assert state_turn(FLOW.flow, "implement.review").template == (
        "review-implement"
    )


def test_blocks_render_in_declared_order_and_parts_stay_apart():
    subject = TurnInput(
        _issue(), FLOW.flow, "implement", relay=True,
        subagents_locked=False,
        checks=TEST_CHECKS,
        guidelines=(GuidelineSection("q.yaml", "regel", "Regel"),),
    )
    rendered = turns.render_turn(
        FLOW.flow,
        state_turn(FLOW.flow, "implement"),
        subject,
        step_turn.PLUG,
    )
    names = [name for name, _ in rendered.parts]
    assert names == list(state_turn(FLOW.flow, "implement").context)
    assert rendered.text(skip=names) == rendered.head + "\n"
