"""Prüffragen im neuen implement: Antworten und Beobachtungen der
Review-Antwort bleiben in den Laufdaten; ohne sie Vertragsfehler."""

import json
from types import SimpleNamespace

import pytest

from ki_dev.flow.model import load_flow
from ki_dev.flow.review_flow import ReviewFlow
from ki_dev.flow_ops.review.answers import ReviewOps
from ki_dev.handoff.package import AnswerError
from ki_dev.ops.checks.preflight_config import CommandSpec
from ki_dev.ops.context.bead_input import BeadInput
from tests.test_package_runner import review_runner

REVIEW = "implement.review"
ANSWERS = {
    "invalid_input": "nichts gefunden",
    "fake_only": "nicht geprüft: kein neuer Code",
    "open_notes": "nichts gefunden",
    "out_of_scope": "nichts gefunden",
}
OBSERVATIONS = ["src/x.py:3 Docstring veraltet"]


def _read(raw: dict, checks=None) -> tuple[dict, str]:
    ops = ReviewOps(ReviewFlow(load_flow("implement")))
    call = SimpleNamespace(issue=BeadInput(
        id="x-1", acceptance_criteria="- AC1: Test",
    ), checks=checks)
    return ops.read(
        call, SimpleNamespace(state=REVIEW), json.dumps(raw)
    )


def _answer(**fields) -> dict:
    return {
        "event": "PASS", "detail": "", "requirement_ref": None,
        **fields,
    }


def test_implement_has_four_review_questions():
    assert list(load_flow("implement").review_questions) == list(
        ANSWERS
    )


@pytest.mark.parametrize("fields", [
    {"observations": []},
    {"answers": {"invalid_input": "x", "fake_only": "x"},
     "observations": []},
    {"answers": ANSWERS},
])
def test_missing_answers_is_contract_error(fields):
    with pytest.raises(AnswerError, match="Review-Antwort ungültig"):
        _read(_answer(**fields))


def test_answers_and_observations_kept_and_pass_finalizes(tmp_path):
    update, event = _read(
        _answer(answers=ANSWERS, observations=OBSERVATIONS)
    )
    assert event == "PASS"
    assert update["answers"] == ANSWERS
    assert update["observations"] == OBSERVATIONS

    def turns(handoff):
        if handoff.state == REVIEW:
            return {"event": event, "update": update}
        return {"event": "done", "update": {}}

    result = review_runner(tmp_path, turns).start({})
    assert result["status"] == "finished"
    assert result["state"] == "finished"
    assert [edge.event for edge in result["path"]][-4:] == [
        "frozen", "history_finalized", "final_ok", "integrated",
    ]
    assert result["data"]["answers"] == ANSWERS
    assert result["data"]["observations"] == OBSERVATIONS


PROFILE_CHECKS = (CommandSpec("betroffene Tests", ("pytest",), 60.0),)


def _fix(**control) -> dict:
    return _answer(
        event="fix", detail="AC1 fehlt", requirement_ref="AC1",
        answers=ANSWERS, observations=[], **control,
    )


def test_control_names_the_profile_checks_of_the_run():
    """Lauf ige-6144n-1: das Profil bestimmt die Prüfungen des
    Vorlaufs, also auch die Namen in preflight_args."""
    update, event = _read(
        _fix(preflight_args={"betroffene Tests": "-k neu"}),
        PROFILE_CHECKS,
    )
    assert event == "fix"
    assert update["control"]["args"] == {
        "betroffene Tests": "-k neu",
    }


def test_control_with_project_check_name_refused_under_profile():
    with pytest.raises(AnswerError, match="betroffene Tests"):
        _read(_fix(preflight_args={"tests": "-k neu"}), PROFILE_CHECKS)
