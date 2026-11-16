"""CLI-Steuerfelder: geschlossenes Schema und gemeinsame Deutung."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from jsonschema import Draft202012Validator

from ki_dev.flow.review_flow import load_review_flow
from ki_dev.flow_ops.review.answers import ReviewOps
from ki_dev.ops.checks.options import (
    CONTROL_SCHEMA,
    check_control,
    control_from,
    normalize_control,
)
from ki_dev.ops.checks.preflight import load_preflight_config
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.review_decision import (
    ReviewContractError,
    cli_schema,
    parse_verdict,
    review_schema,
)
from ki_dev.step.package import AnswerError
from tests.turn_helpers import REVIEW_FINDINGS

FLOW = load_review_flow("implement")
ISSUE = BeadInput(acceptance_criteria="1. Kriterium")
FIELDS = ("preflight_args", "preflight_skip")


def _answer(event="decision", **fields):
    return {
        "event": event,
        "detail": "Prüfumfang eingrenzen",
        "requirement_ref": None,
        **REVIEW_FINDINGS,
        **fields,
    }


def _parse(path, answer):
    if path == "package":
        update, _ = ReviewOps(FLOW)._verdict(
            json.dumps(answer),
            SimpleNamespace(issue=ISSUE, checks=None),
        )
        return update["control"]
    core = normalize_control(answer)
    verdict = parse_verdict(core, FLOW.flow, CONTROL_SCHEMA)
    check_control(
        verdict, core, lambda: load_preflight_config(Path.cwd())
    )
    args, skip = control_from(core)
    return {"args": dict(args), "skip": dict(skip)}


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


@pytest.mark.parametrize("path", ["package", "contract"])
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


@pytest.mark.parametrize("path", ["package", "contract"])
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


@pytest.mark.parametrize("path", ["package", "contract"])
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
    with pytest.raises((AnswerError, ReviewContractError),
                       match=field + ".*" + message):
        _parse(path, _answer(**{field: entries}))


@pytest.mark.parametrize("path", ["package", "contract"])
@pytest.mark.parametrize("field", FIELDS)
def test_nonempty_arrays_still_fail_with_pass(tmp_path, monkeypatch,
                                            path, field):
    monkeypatch.chdir(tmp_path)
    with pytest.raises((AnswerError, ReviewContractError),
                       match="bei PASS"):
        _parse(path, _answer("PASS", **{
            field: [{"name": "tests", "value": "-x"}],
        }))


@pytest.mark.parametrize("path", ["package", "contract"])
@pytest.mark.parametrize("field", FIELDS)
def test_unknown_checks_still_fail(project, path, field):
    with pytest.raises((AnswerError, ReviewContractError),
                       match="keine konfigurierte Prüfung"):
        _parse(path, _answer(**{
            field: [{"name": "missing", "value": "Eingrenzung"}],
        }))
