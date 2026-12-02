"""Jede Regel steht in einer Review-Erstübergabe genau einmal."""

import pytest

from ki_dev.flow.model import load_flow
from ki_dev.flow.templates import text as template_text
from ki_dev.ops.checks.preflight_config import (
    CommandResult,
    PreflightReport,
)
from ki_dev.ops.context.bead_input import BeadInput
from tests.test_review_base_size import _states
from tests.turn_helpers import render_base_handoff, render_handoff

ISSUE = BeadInput(
    id="x-1", title="Kurz", description="A", design="D",
    acceptance_criteria="1. [error] F", source_refs=["a.md#L1-L2"],
)
VERDICT = template_text("turns", "verdict")
VERDICT_PARTIAL = template_text("turns", "verdict-partial")
RULES = template_text("turns", "review-rules")
REVIEW_STATES = [
    (flow_name, state)
    for flow_name, state in _states()
    if state.endswith(".review")
]
IDS = [state for _, state in REVIEW_STATES]


def _outside(handoff: str, *texts: str) -> str:
    for text in texts:
        handoff = handoff.replace(text, "")
    return handoff


@pytest.mark.parametrize(("_flow", "state"), REVIEW_STATES, ids=IDS)
def test_verdict_rule_stands_once(_flow, state):
    handoff = render_base_handoff(ISSUE, state, relay=False)
    assert handoff.count(VERDICT) == 1
    rest = _outside(handoff, VERDICT)
    assert "PASS oder" not in rest
    assert "stärksten Klasse" not in rest


@pytest.mark.parametrize(("_flow", "state"), REVIEW_STATES, ids=IDS)
def test_tool_ban_and_authority_stand_once(_flow, state):
    handoff = render_base_handoff(ISSUE, state, relay=False)
    assert handoff.count(RULES) == 1
    rest = _outside(handoff, RULES)
    for word in ("Folgemodelle", "Autorität", "Formatter", "Linter"):
        assert word not in rest


def test_scope_to_decision_is_one_sentence_in_implement_review():
    handoff = render_base_handoff(
        ISSUE, "implement.review", relay=False
    )
    assert handoff.count("stillschweigende Entscheidung") == 1
    (line,) = [
        line for line in handoff.splitlines()
        if "stillschweigende Entscheidung" in line
    ]
    assert line.count(".") == 1
    assert "decision" in line


def test_scope_question_names_no_finding_class():
    flow = load_flow("implement")
    question = flow.review_questions["out_of_scope"]
    for name in ("decision", "source", "fix", "PASS"):
        assert name not in question


def test_partial_run_offers_no_pass():
    report = PreflightReport(
        started_at="2026-12-02T00:00:00+00:00",
        commands=(
            CommandResult(
                "lint", ("true",), "skipped", None, "", False,
                skip_reason="nur Doku",
            ),
        ),
        valid=True,
        artifact="a.json",
    )
    assert report.partial
    handoff = render_handoff(
        ISSUE, "implement.review", report=report,
        pass_allowed=False, relay=False,
    )
    assert handoff.count(VERDICT_PARTIAL) == 1
    assert VERDICT not in handoff
    assert "PASS oder" not in handoff
    assert handoff.count("stärkste Befundklasse") == 1


@pytest.mark.parametrize(("flow_name", "state"), REVIEW_STATES, ids=IDS)
def test_class_order_stands_once_in_class_line(flow_name, state):
    handoff = render_base_handoff(ISSUE, state, relay=False)
    flow = load_flow(flow_name)
    assert "Vorrang" not in handoff
    assert " > ".join(flow.priority) not in handoff
    assert handoff.count("stärkste zuerst") == 1
    (line,) = [
        line for line in handoff.splitlines()
        if line.startswith("Befundklassen, stärkste zuerst:")
    ]
    positions = [line.index(f"{name} = ") for name in flow.priority]
    assert positions == sorted(positions)
    for name in flow.priority:
        assert line.count(f"{name} = ") == 1


@pytest.mark.parametrize(("_flow", "state"), REVIEW_STATES, ids=IDS)
def test_verdict_wording_only_in_verdict_rule(_flow, state):
    handoff = render_base_handoff(ISSUE, state, relay=False)
    rest = _outside(handoff, VERDICT)
    assert "PASS oder" not in rest
    assert "Vorrang" not in rest


@pytest.mark.parametrize(("_flow", "state"), REVIEW_STATES, ids=IDS)
def test_class_duty_per_finding_stands_once(_flow, state):
    handoff = render_base_handoff(ISSUE, state, relay=False)
    assert handoff.count("Nenne je Befund seine Klasse") == 1
    assert "Je Befund Klasse" not in handoff


@pytest.mark.parametrize(("flow_name", "state"), REVIEW_STATES, ids=IDS)
def test_effect_of_each_class_and_pass_stands_once(flow_name, state):
    handoff = render_base_handoff(ISSUE, state, relay=False)
    flow = load_flow(flow_name)
    for item in flow.finding_classes.values():
        assert handoff.count(item.effect) == 1
    assert handoff.count(f"PASS: {flow.pass_effect}.") == 1
    assert handoff.count("PASS: der Lauf") == 1


@pytest.mark.parametrize(("_flow", "state"), REVIEW_STATES, ids=IDS)
def test_decisions_are_not_stated_twice(_flow, state):
    handoff = render_base_handoff(ISSUE, state, relay=False)
    for text in (
        "Unentscheidbare Konflikte",
        "nur der Mensch kann entscheiden",
        "ist Klasse source",
    ):
        assert text not in handoff


def test_partial_run_names_effects_of_classes_but_not_of_pass():
    handoff = render_handoff(
        ISSUE, "implement.review", pass_allowed=False, relay=False
    )
    flow = load_flow("implement")
    assert "PASS: der Lauf" not in handoff
    for item in flow.finding_classes.values():
        assert handoff.count(item.effect) == 1
