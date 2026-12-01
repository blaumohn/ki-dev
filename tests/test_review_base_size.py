"""Fester Text der Review-Übergabe von implement bleibt kurz."""

import pytest

from ki_dev.flow.model import load_flow
from ki_dev.flow.templates import text as template_text
from ki_dev.flow_ops.review.model import FLOW_LIMITS, FinalizationModel
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.runner.session_handoff import held_guards
from tests.turn_helpers import render_base_handoff

FIXED_MAX_CHARS = 3000
# Vorübergehende Ausnahme (Entscheidung des Menschen zu bd:q2bf): Die
# Zeile des Unter-Agenten-Verbots zählt nicht zum festen Text. Sie
# entfällt mit bd:2bgu.
NOT_COUNTED = template_text("turns", "no-subagents") + "\n"
ANSWER_KEYS = (
    "event", "detail", "requirement_ref", "answers", "observations",
    "preflight_args", "preflight_skip",
)


@pytest.fixture(name="handoff")
def _handoff():
    """Basis der Agentenübergabe ohne Eltern, Rückmeldung, Leitlinien
    und Bericht, mit den Wächtern einer ersten Runde nach grünem
    Vorlauf."""
    model = FinalizationModel(
        None, {"facts": ["full_checks"]}, {"flow": FLOW_LIMITS},
    )
    issue = BeadInput(
        id="x-1", title="Kurz", description="A", design="D",
        acceptance_criteria="1. [error] F",
    )
    return render_base_handoff(
        issue, "implement.review",
        guards=held_guards(load_flow("implement"), model),
        relay=False,
    )


def test_fixed_review_text_stays_within_limit(handoff):
    assert handoff.count(NOT_COUNTED) == 1
    fixed = handoff.replace(NOT_COUNTED, "", 1)
    assert len(fixed) <= FIXED_MAX_CHARS, (
        f"Fester Text der Review-Basis: {len(fixed)} Zeichen, "
        f"Grenze {FIXED_MAX_CHARS}"
    )


def test_every_question_and_answer_key_is_in_handoff(handoff):
    questions = load_flow("implement").review_questions
    assert questions
    for key, text in questions.items():
        assert text.strip()
        assert f"- {key}: {text}" in handoff
    for key in ANSWER_KEYS:
        assert key in handoff
