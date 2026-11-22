"""PASS verwirft Prüfsteuerung und vermerkt sie im Review-Verlauf."""

import json
from types import SimpleNamespace

import pytest

from ki_dev.flow_ops.implement.machine import IMPLEMENT
from ki_dev.flow_ops.implement.review_output import (
    parse_review_decision,
)
from ki_dev.flow_ops.review.answers import ReviewOps
from ki_dev.handoff.package import AnswerError
from tests.test_review_control_cli import FLOW, ISSUE, _answer
from tests.test_runner_cli_package import (
    invoke,
    profile,
    writing_mock,
)
from tests.test_runner_cli_package import (
    project as project_fixture,
)

NOTICE = "Prüfsteuerung bei PASS ignoriert"
CONTROLS = [
    {"preflight_args": {"unknown": '"'}},
    {"preflight_skip": {"unknown": ""}},
    {"preflight_args": {"unknown": "-x"},
     "preflight_skip": {"unknown": "Grund"}},
]


@pytest.mark.parametrize("controls", CONTROLS)
@pytest.mark.parametrize("arrays", [False, True])
@pytest.mark.parametrize("boundary", ["package", "identity"])
def test_pass_drops_controls_without_config(
    tmp_path, monkeypatch, controls, arrays, boundary,
):
    monkeypatch.chdir(tmp_path)
    if arrays:
        controls = {key: [{"name": name, "value": value}
                          for name, value in entries.items()]
                    for key, entries in controls.items()}
    answer = _answer(
        "PASS", observations=["Vorhandener Hinweis"], **controls
    )
    if boundary == "package":
        update, event = ReviewOps(FLOW)._verdict(
            json.dumps(answer),
            SimpleNamespace(issue=ISSUE, checks=None),
        )
        assert event == "PASS"
        assert update["control"] == {"args": {}, "skip": {}}
        observations = update["observations"]
    else:
        answer["answers"] = dict.fromkeys(
            IMPLEMENT.review_questions, "geprüft"
        )
        decision = parse_review_decision(
            json.dumps(answer | {"run_id": "r1", "round_id": 1}),
            run_id="r1", round_id=1,
        )
        assert decision.event == "PASS"
        assert not decision.preflight_args
        assert not decision.preflight_skip
        observations = decision.observations
    assert list(observations) == ["Vorhandener Hinweis", NOTICE]


@pytest.mark.parametrize("controls", [{}, {"preflight_args": [],
                                          "preflight_skip": []}])
def test_pass_without_controls_has_no_notice(controls):
    update, event = ReviewOps(FLOW)._verdict(
        json.dumps(_answer("PASS", **controls)),
        SimpleNamespace(issue=ISSUE, checks=None),
    )
    assert event == "PASS"
    assert update["observations"] == []


@pytest.mark.parametrize("field", ["preflight_args", "preflight_skip"])
def test_pass_still_rejects_wrong_control_types(field):
    with pytest.raises(AnswerError, match=field):
        ReviewOps(FLOW)._verdict(
            json.dumps(_answer("PASS", **{field: None})),
            SimpleNamespace(issue=ISSUE, checks=None),
        )


@pytest.fixture
def project(tmp_path, monkeypatch):
    return project_fixture.__wrapped__(tmp_path, monkeypatch)


@pytest.mark.parametrize("controls", CONTROLS)
def test_cli_history_shows_ignored_control_under_review(
    tmp_path, project, monkeypatch, controls,
):
    writing_mock(monkeypatch)
    path = profile(
        tmp_path, project, review=[_answer("PASS", **controls)]
    )
    result = invoke(tmp_path, "start", "x-1", "--profile", str(path),
                    "--run-id", "pass-control")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == "finished"
    result = invoke(tmp_path, "history", "pass-control")
    assert result.exit_code == 0, result.output
    assert "Review    PASS" in result.output
    assert "Beobachtung: " + NOTICE in result.output
    assert result.output.index("Review") < result.output.index(NOTICE)
