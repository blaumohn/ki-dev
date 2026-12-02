"""Der Review-Auftrag verweist auf die mitgelieferten Leitlinien."""

from ki_dev.flow_ops.review.write_answer import review_detail_limit
from ki_dev.handoff.turn import hand_over, require_valid
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.context.blocks import state_turn
from ki_dev.ops.context.guidelines import (
    GuidelineSection,
    NoGuidelineSources,
)
from ki_dev.ops.context.turn_input import TurnInput
from tests.turn_helpers import phase_flow

SENTENCE = "Prüfe nach LEITLINIEN."


def _review_handoff(guidelines):
    issue = BeadInput(
        id="x-1", title="Kurz", description="A", design="D",
        acceptance_criteria="1. [error] F",
    )
    flow = phase_flow("implement.review").flow
    state = "implement.review"
    require_valid(issue, flow, state)
    subject = TurnInput(
        issue, flow, state, relay=True,
        subagents_locked=False, guidelines=guidelines,
        review_detail_limit=review_detail_limit(flow, state),
    )
    return hand_over(flow, state_turn(flow, state), subject)


def test_review_checks_supplied_guidelines():
    guidelines = (GuidelineSection("q.yaml", "regel", "REGEL"),)
    text = _review_handoff(guidelines)
    assert SENTENCE in text
    assert (
        "LEITLINIEN (mitgeliefert; gesonderter Block nach der Übergabe)"
        in text
    )
    assert "REGEL" in text


def test_review_without_declared_guidelines_remains_valid():
    text = _review_handoff(NoGuidelineSources())
    assert SENTENCE in text
    assert "LEITLINIEN: keine (Repo deklariert keine Quellen)" in text
