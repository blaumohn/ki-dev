"""CLI-Steuerfelder: geschlossenes Schema und gemeinsame Deutung."""

import json
from types import SimpleNamespace

import pytest
from jsonschema import Draft202012Validator

from ki_dev.flow.review_flow import load_review_flow
from ki_dev.flow_ops.implement.review_output import (
    parse_review_decision,
    review_output_schema,
)
from ki_dev.flow_ops.review.answers import ReviewOps
from ki_dev.ops.checks.options import (
    CONTROL_SCHEMA,
    normalize_control,
)
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.review_decision import (
    ReviewContractError,
    cli_schema,
    review_schema,
)
from ki_dev.runner.review_output import AgentProtocolError
from ki_dev.step.package import AnswerError
from tests.turn_helpers import REVIEW_FINDINGS as LEGACY_REVIEW_FINDINGS

FLOW = load_review_flow("implement")
ISSUE = BeadInput(acceptance_criteria="1. Kriterium")
FIELDS = ("preflight_args", "preflight_skip")
REVIEW_FINDINGS = {
    **LEGACY_REVIEW_FINDINGS,
    "answers": {
        **LEGACY_REVIEW_FINDINGS["answers"],
        "out_of_scope": "nichts gefunden",
    },
}


def _answer(event="decision", **fields):
    return {
        "event": event,
        "detail": "Prüfumfang eingrenzen",
        "requirement_ref": None,
        **REVIEW_FINDINGS,
        **fields,
    }


def _parse(path, answer):
    if path == "new":
        update, _ = ReviewOps(FLOW)._verdict(
            json.dumps(answer),
            SimpleNamespace(issue=ISSUE, checks=None),
        )
        return update["control"]
    answer = {**answer, "answers": LEGACY_REVIEW_FINDINGS["answers"]}
    decision = parse_review_decision(
        json.dumps({"run_id": "r", "round_id": 1, **answer}),
        run_id="r", round_id=1,
    )
    return {
        "args": dict(decision.preflight_args),
        "skip": dict(decision.preflight_skip),
    }


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "pyproject.toml").write_text(
        '[tool.ki-dev.handoff.preflight]\n'
        '[[tool.ki-dev.handoff.preflight.checks]]\n'
        'name = "tests"\nargv = ["pytest"]\ntimeout_s = 10\n'
    )


def _check_objects(schema):
    if isinstance(schema, dict):
        if schema.get("type") == "object":
            assert schema["additionalProperties"] is False
            assert set(schema["required"]) == set(schema["properties"])
        for value in schema.values():
            _check_objects(value)
    elif isinstance(schema, list):
        for value in schema:
            _check_objects(value)


@pytest.mark.parametrize("phase", ["implement", "graph", "map"])
def test_cli_schema_requires_closed_control_arrays(phase):
    flow = load_review_flow(phase).flow
    schema = cli_schema(flow)
    _check_objects(schema)
    _check_objects(review_output_schema())
    Draft202012Validator.check_schema(schema)
    for field in FIELDS:
        assert field in schema["required"]
        prop = schema["properties"][field]
        assert prop["type"] == "array"
        assert prop["items"]["properties"] == {
            "name": {"type": "string"},
            "value": {"type": "string"},
        }
    contract = review_schema(flow, CONTROL_SCHEMA)
    for field in FIELDS:
        assert field not in contract["required"]
        assert contract["properties"][field]["type"] == "object"


@pytest.mark.parametrize("path", ["new", "old"])
@pytest.mark.parametrize(
    ("field", "value", "key"),
    [("preflight_args", "-x", "args"),
     ("preflight_skip", "Gezielte Eingrenzung", "skip")],
)
def test_control_arrays_match_maps(project, path, field, value, key):
    array = [{"name": "tests", "value": value}]
    answer = _answer(**dict.fromkeys(FIELDS, []))
    answer[field] = array
    assert Draft202012Validator(cli_schema(FLOW.flow)).is_valid(answer)
    received = _parse(path, answer)
    mapped = _parse(path, _answer(**{field: {"tests": value}}))
    assert received == mapped
    assert received[key] == {"tests": value}


@pytest.mark.parametrize("path", ["new", "old"])
@pytest.mark.parametrize("event", ["PASS", "decision"])
def test_empty_arrays_equal_missing_fields(tmp_path, monkeypatch,
                                          path, event):
    # Ohne Konfiguration muss eine Antwort ohne Steuerung gültig sein.
    monkeypatch.chdir(tmp_path)
    empty = _answer(event, **dict.fromkeys(FIELDS, []))
    assert _parse(path, empty) == _parse(path, _answer(event))
    assert _parse(path, empty) == {"args": {}, "skip": {}}


@pytest.mark.parametrize("field", FIELDS)
def test_duplicate_names_raise_contract_error_without_raw_values(field):
    with pytest.raises(ReviewContractError) as caught:
        normalize_control({field: [
            {"name": "secret-name", "value": "secret-value"},
            {"name": "secret-name", "value": "other"},
        ]})
    assert f"{field}.1.name" in str(caught.value)
    assert "secret" not in str(caught.value)


@pytest.mark.parametrize("path", ["new", "old"])
@pytest.mark.parametrize("field", FIELDS)
@pytest.mark.parametrize(
    ("entries", "message"),
    [
        ([{"name": "tests", "value": "-x"}] * 2, r"1.name"),
        ([{"name": "tests"}], "required"),
        ([{"name": "tests", "value": None}], "0.value"),
        ([{"name": 7, "value": "-x"}], "0.name"),
        ([{"name": "tests", "value": "-x", "extra": 1}],
         "additionalProperties"),
        ([None], "0"),
        (None, "falscher Typ"),
    ],
)
def test_invalid_controls_fail_at_both_boundaries(path, field, entries,
                                                message):
    with pytest.raises((AnswerError, AgentProtocolError),
                       match=field + ".*" + message):
        _parse(path, _answer(**{field: entries}))


@pytest.mark.parametrize("path", ["new", "old"])
@pytest.mark.parametrize("field", FIELDS)
def test_nonempty_arrays_still_fail_with_pass(tmp_path, monkeypatch,
                                            path, field):
    monkeypatch.chdir(tmp_path)
    with pytest.raises((AnswerError, AgentProtocolError),
                       match="bei PASS"):
        _parse(path, _answer("PASS", **{
            field: [{"name": "tests", "value": "-x"}],
        }))


@pytest.mark.parametrize("path", ["new", "old"])
@pytest.mark.parametrize("field", FIELDS)
def test_unknown_checks_still_fail(project, path, field):
    with pytest.raises((AnswerError, AgentProtocolError),
                       match="keine konfigurierte Prüfung"):
        _parse(path, _answer(**{
            field: [{"name": "missing", "value": "Eingrenzung"}],
        }))
