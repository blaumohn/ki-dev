"""Codex-strict-Schemata und kompatible freie Worker-Antworten."""

import json
from types import SimpleNamespace

import pytest
from jsonschema import Draft202012Validator

from ki_dev.flow.model import load_flow
from ki_dev.flow_ops.review.cli_form import strict_violations
from ki_dev.handoff.package import AnswerError, load_package_ops
from ki_dev.review_decision import (
    DEFAULT_REVIEW_DETAIL_MAX_CHARS as LIMIT,
)
from ki_dev.review_decision import (
    cli_schema,
)
from ki_dev.runner.call_schema import role_of


@pytest.fixture
def package():
    return load_package_ops(load_flow("implement"))


def test_all_implement_turn_schemas_are_strict(package):
    flow = load_flow("implement")
    turn_states = {
        state.id for state in flow.states.values()
        if any(op.turn is not None for op in state.operations)
    }
    assert set(package.output_schemas) == turn_states
    for state, schema in package.output_schemas.items():
        if role_of(flow, state) is None:
            continue
        assert strict_violations(schema) == [], state
    assert strict_violations(
        cli_schema(flow, LIMIT, "implement.review")
    ) == []


@pytest.mark.parametrize("state", ["implement", "implement.correction"])
@pytest.mark.parametrize("answer, update", [
    ({}, {"feedback": None}),
    ({"feedback": None}, {"feedback": None}),
    ({"feedback": "x"}, {"feedback": "x"}),
])
def test_worker_feedback_keeps_internal_form(
    package, state, answer, update
):
    assert package.read(
        SimpleNamespace(), SimpleNamespace(state=state),
        json.dumps(answer),
    ) == (update | {"decision_text": None}, "done")


@pytest.mark.parametrize("feedback", ["", " ", "\n\t"])
def test_blank_worker_feedback_is_rejected(package, feedback):
    with pytest.raises(AnswerError, match="feedback: pattern"):
        package.read(
            SimpleNamespace(), SimpleNamespace(state="implement"),
            json.dumps({"feedback": feedback}),
        )


def test_worker_cli_requires_nullable_feedback(package):
    validator = Draft202012Validator(
        package.output_schemas["implement"]
    )
    assert validator.is_valid({"event": "done", "feedback": None})
    assert validator.is_valid({"event": "done", "feedback": "x"})
    assert not validator.is_valid({})
    assert not validator.is_valid({"feedback": 1})


@pytest.mark.parametrize("required", [None, [], ["a"], ["a", "b", "c"]])
def test_strict_violations_reports_incomplete_required(required):
    schema = {
        "type": "object", "additionalProperties": False,
        "properties": {"a": {"type": "string"}, "b": {}},
    }
    if required is not None:
        schema["required"] = required
    assert strict_violations(schema) == ["$"]


@pytest.mark.parametrize("additional", [None, True, {}])
def test_strict_violations_reports_nested_open_object(additional):
    child = {
        "type": ["object", "null"], "required": ["a"],
        "properties": {"a": {"type": "string"}},
    }
    if additional is not None:
        child["additionalProperties"] = additional
    schema = {
        "type": "array",
        "items": {"anyOf": [{"type": "null"}, child]},
    }
    assert strict_violations(schema) == ["$.items.anyOf[1]"]


def test_strict_violations_checks_definitions_and_ignores_data():
    schema = {
        "$defs": {"entry": {"type": "object"}},
        "enum": [{"type": "object"}],
    }
    assert strict_violations(schema) == ["$.$defs.entry"]
