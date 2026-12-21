"""Gemeinsames Antwortschema bei verschiedenen Antwortfeldern."""

import json
from copy import deepcopy

import pytest
from jsonschema import Draft202012Validator

from ki_dev.adapter.executors import ClaudeCliAdapter, CodexCliAdapter
from ki_dev.flow.model import load_flow, load_flow_file
from ki_dev.handoff.package import load_package_ops
from ki_dev.runner.call_schema import call_schema
from tests.test_call_schema import LETTER, PHASES, REVISION, STATES
from tests.test_call_schema import two_states as two_states
from tests.test_flow_package_external import (
    external_package as external_package,
)
from tests.test_flow_package_external import (
    payload_package as payload_package,
)


@pytest.fixture
def group(two_states):
    """Ablauf und veränderliche Schemata seiner zwei Zustände."""
    flow = load_flow_file(two_states)
    schemas = load_package_ops(flow).output_schemas
    return flow, deepcopy(dict(schemas))


def test_only_claude_caches_the_answer_schema():
    assert ClaudeCliAdapter.answer_schema_cached is True
    assert CodexCliAdapter.answer_schema_cached is False


def test_without_join_different_fields_keep_their_schema(group):
    _assert_own_schemas(*group, join_fields=False)


def _assert_own_schemas(flow, schemas, *, join_fields=True):
    before = deepcopy(schemas)
    for state in STATES:
        sent = call_schema(
            flow, schemas, state, join_fields=join_fields
        )
        assert sent is schemas[state]
    assert schemas == before


def _joint(flow, schemas):
    """Schema der Gruppe; für alle Zustände derselbe Text."""
    before = deepcopy(schemas)
    first, second = (
        call_schema(flow, schemas, state, join_fields=True)
        for state in STATES
    )
    assert json.dumps(first) == json.dumps(second)
    assert schemas == before
    Draft202012Validator.check_schema(first)
    assert not {"anyOf", "oneOf", "allOf"} & set(first)
    return first


def test_different_field_has_any_of_at_the_field(group):
    joint = _joint(*group)
    assert joint["properties"]["count"] == {"anyOf": [
        {"type": "integer", "minimum": 0},
        {"type": "string", "minLength": 1},
    ]}
    assert joint["required"] == ["event", "count"]
    assert joint["additionalProperties"] is False


@pytest.mark.parametrize(("first", "second", "expected"), [
    ({"maxLength": 9}, {"maxLength": 20}, {"maxLength": 20}),
    ({"maxLength": 9}, {}, {"anyOf": [{"maxLength": 9}, {}]}),
    ({"enum": ["b", None]}, {"enum": ["a", "b"]},
     {"enum": ["a", "b", None]}),
    ({"enum": [1]}, {"enum": [True]}, {"enum": [1, True]}),
    ({"const": 1}, {"const": True},
     {"anyOf": [{"const": 1}, {"const": True}]}),
    (True, {"type": "null"}, {"anyOf": [True, {"type": "null"}]}),
])
def test_field_variants(group, first, second, expected):
    flow, schemas = group
    for state, field in zip(STATES, (first, second), strict=True):
        schemas[state]["properties"]["extra"] = field
    joint = _joint(flow, schemas)["properties"]["extra"]
    assert json.dumps(joint) == json.dumps(expected)


def test_own_answers_satisfy_the_joint_schema(group):
    flow, schemas = group
    schemas["check"] |= {
        "if": {"properties": {"note": {"const": "gekürzt"}}},
        "then": {"properties": {"count": {"const": "drei"}}},
        "else": {"required": ["event"]},
        "$defs": {"text": {"type": "string"}},
    }
    schemas["check"]["properties"]["more"] = {"$ref": "#/$defs/text"}
    joint = _joint(flow, schemas)
    assert not {"if", "then", "else"} & set(joint)
    for state, answer in (
        ("read", LETTER),
        ("check", REVISION),
        ("check", {**REVISION, "more": "Text"}),
    ):
        assert Draft202012Validator(schemas[state]).is_valid(answer)
        assert Draft202012Validator(joint).is_valid(answer)


def test_condition_shared_by_all_states_stays(group):
    flow, schemas = group
    shared = {"required": ["event"]}
    for state in STATES:
        schemas[state]["not"] = {"required": ["never"]}
        schemas[state]["then"] = shared
    schemas["read"]["if"] = shared
    joint = _joint(flow, schemas)
    assert joint["not"] == {"required": ["never"]}
    assert joint["then"] == shared
    assert "if" not in joint


def _other_definition(schemas):
    schemas["read"]["$defs"] = {"text": {"type": "string"}}
    schemas["check"]["$defs"] = {"text": {"type": "integer"}}


def _open_fields(schemas):
    schemas["check"]["additionalProperties"] = True


def _missing_closure(schemas):
    del schemas["check"]["additionalProperties"]


def _pattern_fields(schemas):
    schemas["check"]["patternProperties"] = {"^x": {"type": "string"}}


def _nullable_answer(schemas):
    schemas["check"]["type"] = ["object", "null"]


def _foreign_reference(schemas):
    schemas["check"]["properties"]["more"] = {
        "type": "array", "items": {"$ref": "#/properties/note"},
    }


@pytest.mark.parametrize("change", [
    _other_definition, _open_fields, _missing_closure,
    _pattern_fields, _nullable_answer, _foreign_reference,
])
def test_group_that_cannot_join_keeps_each_own_schema(group, change):
    flow, schemas = group
    change(schemas)
    _assert_own_schemas(flow, schemas)


def test_incompatible_member_does_not_disturb_the_others():
    flow = load_flow("materialize")
    schemas = deepcopy(dict(load_package_ops(flow).output_schemas))
    schemas["cut"]["additionalProperties"] = True
    others = ("materialize", "materialize.correction", "cut.correction")
    for join_fields in (False, True):
        assert call_schema(
            flow, schemas, "cut", join_fields=join_fields
        ) is schemas["cut"]
        assert len({
            json.dumps(call_schema(
                flow, schemas, state, join_fields=join_fields
            )) for state in others
        }) == 1


def test_fresh_state_keeps_its_schema(two_states):
    text = two_states.read_text("utf-8")
    turn = 'template = "read", role = "reader"'
    head, tail = text.split('id = "check"\n')
    two_states.write_text(
        f'{head}id = "check"\n'
        + tail.replace(turn, f'{turn}, session = "fresh"', 1),
        "utf-8",
    )
    flow = load_flow_file(two_states)
    schemas = dict(load_package_ops(flow).output_schemas)
    _assert_own_schemas(flow, schemas)


@pytest.mark.parametrize("phase", PHASES)
def test_delivered_flows_send_the_same_schema_either_way(phase):
    flow = load_flow(phase)
    schemas = load_package_ops(flow).output_schemas
    for state in schemas:
        plain, joint = (
            call_schema(flow, schemas, state, join_fields=join)
            for join in (False, True)
        )
        assert json.dumps(plain) == json.dumps(joint)
