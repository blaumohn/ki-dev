"""Erstübergaben halten 10 % Abstand zur Grenze des Empfängers."""

import pytest

from ki_dev.flow.model import load_flow
from ki_dev.flow.review_flow import load_review_flow, review_flow_files
from ki_dev.flow_ops.review.model import FLOW_LIMITS, FinalizationModel
from ki_dev.handoff_limit import DEFAULT_BASE_MAX_CHARS
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.runner.session_handoff import held_guards
from tests.turn_helpers import render_base_handoff

FIXED_MAX_CHARS = 3000
MARGIN = 0.9
"""Zielabstand: höchstens 90 % der Grenze des Empfängers."""

ANSWER_KEYS = (
    "event", "detail", "requirement_ref", "answers", "observations",
    "preflight_args", "preflight_skip",
)

ISSUE = BeadInput(
    id="x-1", title="Kurz", description="A", design="D",
    acceptance_criteria="1. [error] F", source_refs=["a.md#L1-L2"],
)


def _states() -> list[tuple[str, str]]:
    """(Ablauf, Zustand) je Phase: Schreib- und Review-Zustand."""
    return [
        (flow_name, state)
        for flow_name in review_flow_files().values()
        for phase in load_review_flow(flow_name).flow.phases
        for state in (phase, f"{phase}.review")
    ]


def _guards(flow_name: str) -> frozenset[str]:
    """Wächter einer ersten Runde nach grünem Vorlauf."""
    model = FinalizationModel(
        None, {"facts": ["full_checks"]}, {"flow": FLOW_LIMITS},
    )
    return held_guards(load_flow(flow_name), model)


def _handoff(flow_name: str, state: str, *, relay: bool) -> str:
    return render_base_handoff(
        ISSUE, state, guards=_guards(flow_name), relay=relay,
    )


@pytest.mark.parametrize(
    ("recipient", "relay", "limit"),
    [
        ("Agent", False, FIXED_MAX_CHARS),
        ("Bote", True, DEFAULT_BASE_MAX_CHARS),
    ],
)
@pytest.mark.parametrize(("flow_name", "state"), _states())
def test_first_handoff_keeps_distance_to_limit(
    flow_name, state, recipient, relay, limit
):
    length = len(_handoff(flow_name, state, relay=relay))
    target = int(limit * MARGIN)
    assert length <= target, (
        f"{flow_name}/{state} an {recipient}: {length} Zeichen, "
        f"Ziel höchstens {target} (Grenze {limit})"
    )


def test_every_question_and_answer_key_is_in_handoff():
    handoff = _handoff("implement", "implement.review", relay=False)
    questions = load_flow("implement").review_questions
    assert questions
    for key, text in questions.items():
        assert text.strip()
        assert f"- {key}: {text}" in handoff
    for key in ANSWER_KEYS:
        assert key in handoff
