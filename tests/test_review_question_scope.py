"""Umfang und Erfüllbarkeit in der Übergabe des Implement-Reviews."""

import pytest

from ki_dev.flow.model import load_flow
from ki_dev.handoff.package import AnswerError
from ki_dev.ops.context.bead_input import BeadInput
from tests.test_package_runner_review_answers import (
    ANSWERS,
    _answer,
    _read,
)
from tests.turn_helpers import render_base_handoff


def _handoff():
    issue = BeadInput(
        id="x-1", title="Test", description="Auftrag", design="Entwurf",
        acceptance_criteria="1. [error] Fehlerfall",
    )
    return render_base_handoff(issue, "implement.review", relay=True)


def test_scope_question_is_transferred_verbatim():
    question = load_flow("implement").review_questions["out_of_scope"]
    assert f"- out_of_scope: {question}" in _handoff()
    assert "Befundklasse decision, nicht PASS und nicht fix" in question


def test_handoff_requires_decision_for_scope_and_unfulfillable():
    handoff = " ".join(_handoff().split())
    assert (
        "unbeauftragte Umfangserweiterung oder stillschweigende "
        "Entscheidung"
    ) in handoff
    assert (
        "Verlangt ein Befund eine Änderung außerhalb des Auftrags, "
        "ist er decision, nicht fix."
    ) in handoff
    assert "„Kriterium im Lauf unerfüllbar“, nicht fix." in handoff
    assert "Umsetzer im Lauf nicht liefern kann" in handoff


def test_missing_scope_answer_is_rejected():
    answers = {
        key: value for key, value in ANSWERS.items()
        if key != "out_of_scope"
    }
    with pytest.raises(AnswerError, match="out_of_scope"):
        _read(_answer(answers=answers, observations=[]))
