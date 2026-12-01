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
