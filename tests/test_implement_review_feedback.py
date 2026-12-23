"""Erstes Review erhält die unbestätigte Umsetzer-Aussage."""

import json

import pytest

from ki_dev.flow.model import FlowError, load_flow, parse_flow, read_raw
from ki_dev.handoff import turn
from tests.test_runner_cli_package import invoke, profile, writing_mock
from tests.test_runner_cli_package import project as project_fixture


@pytest.fixture
def project(tmp_path, monkeypatch):
    return project_fixture.__wrapped__(tmp_path, monkeypatch)


def _run(tmp_path, project, monkeypatch, answer):
    calls = writing_mock(monkeypatch)
    path = profile(tmp_path, project)
    path.write_text(path.read_text().replace(
        "answers = ['{}', '{}']",
        "answers = ['" + json.dumps(answer) + "', '{}']",
    ))
    result = invoke(tmp_path, "start", "x-1", "--profile", str(path),
                    "--run-id", "feedback")
    document = json.loads(result.stdout)
    # Eine zu lange Übergabe hält den Lauf an und endet mit Exit 2.
    too_long = "Basisübergabe zu lang" in (document["reason"] or "")
    assert result.exit_code == (2 if too_long else 0), result.output
    return document, calls


def test_follow_up_review_shows_no_feedback_from_earlier_round(
    tmp_path, project, monkeypatch
):
    calls = writing_mock(monkeypatch)
    questions = dict.fromkeys(
        load_flow("implement").review_questions, "geprüft"
    )
    verdicts = [
        {"event": "fix", "detail": "Befund", "requirement_ref": "AC1",
         "answers": questions, "observations": []},
        {"event": "PASS", "detail": "", "requirement_ref": None,
         "answers": questions, "observations": []},
    ]
    path = profile(tmp_path, project, review=verdicts)
    path.write_text(path.read_text().replace(
        "answers = ['{}', '{}']",
        "answers = ['{\"feedback\": \"ALT\"}', '{}']",
    ))
    result = invoke(tmp_path, "start", "x-1", "--profile", str(path),
                    "--run-id", "feedback")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == "finished"
    assert len(calls) == 4
    assert "ALT" in calls[1].prompt
    second = calls[3].prompt
    assert "ALT" not in second
    assert "Rückmeldung des Schreibagenten" not in second


@pytest.mark.parametrize("feedback", [None, "Nachweis: Test bestanden"])
def test_first_review_receives_unconfirmed_feedback(
    tmp_path, project, monkeypatch, feedback
):
    answer = {} if feedback is None else {"feedback": feedback}
    result, calls = _run(tmp_path, project, monkeypatch, answer)
    assert result["status"] == "finished", result
    prompt = calls[1].prompt
    header = (
        "Rückmeldung des Schreibagenten "
        "(unbestätigte Aussage, nicht geprüft;"
    )
    if feedback is None:
        assert header not in prompt
    else:
        assert header in prompt
        assert feedback in prompt


def test_explicit_null_feedback_renders_no_text(
    tmp_path, project, monkeypatch
):
    result, calls = _run(
        tmp_path, project, monkeypatch, {"feedback": None}
    )
    assert result["status"] == "finished", result
    prompt = calls[1].prompt
    assert "Rückmeldung des Schreibagenten" not in prompt
    assert "null" not in prompt.splitlines()
    assert "feedback: null" not in prompt


def test_long_feedback_respects_handoff_limit(
    tmp_path, project, monkeypatch
):
    feedback = "x" * 600
    checked = []
    check = turn.check_base_length

    def record_check(text, limit, fields):
        checked.append((text, limit.chars))
        check(text, limit, fields)

    monkeypatch.setattr(turn, "check_base_length", record_check)
    result, calls = _run(
        tmp_path, project, monkeypatch, {"feedback": feedback}
    )
    review_checks = [
        (text, limit) for text, limit in checked if feedback in text
    ]
    assert len(review_checks) == 1
    if result["status"] == "stopped":
        assert "base_max_chars" in result["reason"]
        assert len(calls) == 1
        assert len(review_checks[0][0]) > review_checks[0][1]
    else:
        assert result["status"] == "finished", result
        assert feedback in calls[1].prompt
        assert len(review_checks[0][0]) <= review_checks[0][1]


@pytest.mark.parametrize("declaration", [
    {"from": "write"},
    {"from": "write", "optional": "yes"},
    {"from": "write", "optional": True, "extra": 1},
    {"from": "unknown", "optional": True},
])
def test_invalid_optional_input_is_rejected(declaration):
    raw = read_raw("implement")
    raw["phase"][0]["input"]["review"]["feedback"] = declaration
    with pytest.raises(FlowError):
        parse_flow(raw)
