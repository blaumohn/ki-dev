"""Prüffragen, Antwortvertrag, Notizen und Kriterien des Reviews."""

from __future__ import annotations

import json
import re

import pytest
from jsonschema import Draft202012Validator

from ki_dev.flow.model import FlowError, load_flow, parse_flow
from ki_dev.flow.review_flow import ReviewFlow, review_flow_files
from ki_dev.flow_ops.review.answers import ReviewOps
from ki_dev.handoff.package import AnswerError, Call
from ki_dev.handoff.turn import require_valid
from ki_dev.ops.context.bead_input import (
    BeadInput,
    BeadInputInvalidError,
)
from ki_dev.ops.context.beads_reader import (
    BeadsReadError,
    read_issue,
    read_issue_with_notes,
)
from ki_dev.review_decision import (
    DEFAULT_REVIEW_DETAIL_MAX_CHARS as LIMIT,
)
from ki_dev.review_decision import (
    ReviewContractError,
    cli_schema,
    criteria_form_problems,
    parse_verdict,
    review_schema,
)
from ki_dev.runner.handoff import Handoff
from tests.fake_bd_command import BdScript

IMPLEMENT = load_flow("implement")
MAP = load_flow("map")
REVIEW = "implement.review"
OPS = ReviewOps(ReviewFlow(IMPLEMENT))
QUESTIONS = (
    "invalid_input", "fake_only", "open_notes", "out_of_scope",
)


def _core(**over) -> dict:
    return {
        "event": "PASS",
        "detail": "",
        "requirement_ref": None,
        "answers": dict.fromkeys(QUESTIONS, "nichts gefunden"),
        "observations": [],
        **over,
    }


def _read(answer):
    call = Call(BeadInput(acceptance_criteria="1. K"), checks=())
    return OPS.read(call, Handoff(REVIEW, "", {}), json.dumps(answer))


def test_flow_declares_the_four_questions_and_the_marker():
    assert tuple(IMPLEMENT.review_questions) == QUESTIONS
    assert IMPLEMENT.criteria_markers == ("error",)


def test_question_without_text_is_a_flow_error():
    raw = {
        "name": "x",
        "start": "a",
        "final": ["a"],
        "vocabulary": {"kinds": ["final"], "events": ["go"]},
        "state": [{"id": "a", "kind": "final"}],
        "transition": [],
        "finding_class": {
            "fix": {"verdict": "CHANGES", "text": "t", "effect": "e"}
        },
        "priority": ["fix"],
        "pass_effect": "p",
        "review_question": {"q": {}},
    }
    with pytest.raises(FlowError, match="review_question"):
        parse_flow(raw)


# --- Antwortvertrag -------------------------------------------------


def test_verdict_carries_answers_and_observations():
    verdict = parse_verdict(
        _core(observations=["NaN geht durch"]),
        IMPLEMENT,
        detail_limit=LIMIT,
    )
    assert verdict.observations == ("NaN geht durch",)
    assert set(verdict.answers) == set(QUESTIONS)


@pytest.mark.parametrize(
    ("over", "message"),
    [
        ({"answers": {}}, "answers.invalid_input, answers.fake_only"),
        (
            {"answers": {**_core()["answers"], "neu": "x"}},
            "answers.neu: unbekanntes Feld",
        ),
        (
            {"answers": dict.fromkeys(QUESTIONS, " ")},
            "answers.fake_only: muss nichtleerer Text sein",
        ),
        ({"observations": "NaN"}, "observations: falscher Typ"),
        ({"observations": [""]}, "observations.0: muss nichtleer"),
    ],
)
def test_incomplete_findings_are_contract_errors(over, message):
    with pytest.raises(AnswerError, match=message):
        _read(_core(**over))


def test_missing_fields_name_both():
    value = {"event": "PASS", "detail": "", "requirement_ref": None}
    with pytest.raises(
        AnswerError, match="answers, observations: fehlt"
    ):
        _read(value)


def test_flow_without_questions_does_not_know_the_fields():
    value = {
        "event": "PASS",
        "detail": "",
        "requirement_ref": None,
        "observations": ["x"],
    }
    with pytest.raises(
        ReviewContractError, match="observations: unbek"
    ):
        parse_verdict(value, MAP, detail_limit=LIMIT)


def test_observation_keeps_the_event():
    update, event = _read(
        _core(observations=["totals() wirft bei -1"])
    )
    assert event == "PASS"
    assert update["observations"] == ["totals() wirft bei -1"]


# --- Schema für die CLI ---------------------------------------------


def _objects(schema):
    if isinstance(schema, dict):
        if schema.get("type") == "object":
            yield schema
        for value in schema.values():
            yield from _objects(value)
    elif isinstance(schema, list):
        for value in schema:
            yield from _objects(value)


def test_cli_schema_has_the_form_both_clis_accept():
    """Oberstes allOf/anyOf/oneOf/enum/not lehnen beide mit HTTP 400 ab;
    Codex verlangt jedes Feld in ``required``, keine freien Felder."""
    schema = OPS.output_schemas[REVIEW]
    assert schema["type"] == "object"
    assert not {"allOf", "anyOf", "oneOf", "enum", "not"} & set(schema)
    for item in _objects(schema):
        assert item["additionalProperties"] is False
        assert set(item["required"]) == set(item["properties"])
    Draft202012Validator.check_schema(schema)


def test_cli_schema_leaves_the_field_rules_to_ki_dev():
    """Die CLI lässt das durch, ki-dev weist es weiter ab."""
    answer = {
        **_core(event="decision", detail="x", requirement_ref="AC1"),
        "preflight_args": [],
        "preflight_skip": [],
    }
    validator = Draft202012Validator(OPS.output_schemas[REVIEW])
    assert validator.is_valid(answer)
    with pytest.raises(AnswerError, match="requirement_ref"):
        _read(answer)


def test_cli_schema_does_not_change_the_contract_schema():
    assert "allOf" not in cli_schema(IMPLEMENT, LIMIT)
    assert "allOf" in review_schema(IMPLEMENT, detail_limit=LIMIT)


def _bead(**over) -> dict:
    return {
        "id": "x-1",
        "title": "T",
        "description": "D",
        "design": "E",
        "acceptance_criteria": "1. K\n2. [error] entfällt: Grund",
        **over,
    }


def _bd(monkeypatch, tmp_path, bead) -> None:
    BdScript(tmp_path, stdout=json.dumps([bead])).install(monkeypatch)


def test_notes_are_read_separately_from_the_issue(
    monkeypatch, tmp_path
):
    _bd(monkeypatch, tmp_path, _bead(notes="NaN abweisen"))
    issue, notes = read_issue_with_notes("x-1", tmp_path)
    assert issue.design == "E"
    assert notes == "NaN abweisen"
    assert not hasattr(issue, "notes")


@pytest.mark.parametrize("bead", [{}, {"notes": ""}, {"notes": "  \n"}])
def test_no_notes_return_none(monkeypatch, tmp_path, bead):
    _bd(monkeypatch, tmp_path, _bead(**bead))
    _, notes = read_issue_with_notes("x-1", tmp_path)
    assert notes is None


def test_invalid_notes_are_rejected_not_dropped(monkeypatch, tmp_path):
    _bd(monkeypatch, tmp_path, _bead(notes=7))
    with pytest.raises(BeadsReadError, match="notes"):
        read_issue_with_notes("x-1", tmp_path)


def test_read_issue_excludes_notes(monkeypatch, tmp_path):
    """Bead-Notizen sind über den separaten Lesezugriff verfügbar."""
    _bd(monkeypatch, tmp_path, _bead(notes="GEHEIM"))
    assert "GEHEIM" not in repr(read_issue("x-1", tmp_path))
    assert not hasattr(BeadInput(), "notes")


# --- Form der Kriterien ---------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "1. [error] entfällt: nur Doku",
        "1. Normalfall\n2. [error] cost_usd -1: stopped mit Lücke",
        "1. A\n2. [real] echte Klasse\n3. [error] B",
    ],
)
def test_well_formed_criteria_have_no_problems(text):
    assert criteria_form_problems(text, ("error",)) == ()


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("Nur ein Satz [error]", "nicht nummeriert"),
        ("1. A\n2. B", r"kein Kriterium mit \[error\]"),
        ("1. A erwähnt [error] mitten im Satz", r"kein Kriterium mit"),
        ("1. [Error] A", r"kein Kriterium mit"),
    ],
)
def test_form_problems_are_named(text, message):
    (problem,) = criteria_form_problems(text, ("error",))
    assert re.search(message, problem)


def test_flow_without_markers_only_needs_numbers():
    assert criteria_form_problems("1. A", ()) == ()


@pytest.mark.parametrize(
    "criteria",
    ["Unnummeriert", "1. A", "1. A\n3. [error] Lücke in den Nummern"],
)
def test_task_from_badly_formed_bead_is_refused(
    monkeypatch, tmp_path, criteria
):
    _bd(monkeypatch, tmp_path, _bead(acceptance_criteria=criteria))
    issue = read_issue("x-1", tmp_path)
    with pytest.raises(
        BeadInputInvalidError, match="acceptance_criteria"
    ):
        require_valid(issue, IMPLEMENT, "implement")


# --- Wirkung der Urteile --------------------------------------------


def _effect_texts(flow):
    return [
        *(item.effect for item in flow.finding_classes.values()),
        flow.pass_effect,
    ]


@pytest.mark.parametrize(
    "flow_name", sorted(review_flow_files().values())
)
def test_effect_texts_name_no_state_role_or_command(flow_name):
    flow = load_flow(flow_name)
    forbidden = {
        word
        for state_id in flow.states
        for word in (state_id, state_id.split(".")[-1])
    } | set(flow.roles)
    for text in _effect_texts(flow):
        assert text
        assert "`" not in text
        words = set(re.findall(r"\w+", text))
        assert not words & forbidden
