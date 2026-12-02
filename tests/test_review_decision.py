"""Gemeinsamer Review-Vertrag: Kern, Ereignisse, AC-Zerlegung."""

from __future__ import annotations

import json

import pytest
from hypothesis import given
from hypothesis import strategies as st

from ki_dev.flow.model import load_flow
from ki_dev.json_reply import unwrap_json_fence
from ki_dev.review_decision import (
    DEFAULT_REVIEW_DETAIL_MAX_CHARS as LIMIT,
)
from ki_dev.review_decision import (
    ReviewContractError,
    ReviewVerdict,
    bind_requirement,
    criterion_refs,
    load_json_object,
    parse_verdict,
    review_schema,
    split_acceptance_criteria,
)
from tests.turn_helpers import REVIEW_FINDINGS

MAP = load_flow("map")
IMPLEMENT = load_flow("implement")


def _core(event="fix", detail="x", ref="AC1") -> dict:
    return {"event": event, "detail": detail, "requirement_ref": ref}


def test_allowed_events_come_from_the_flow():
    """Ein Vokabular: das event-enum ist PASS plus die Befundklassen
    des jeweiligen Ablaufs, keine Code-Konstante."""
    for flow in (MAP, IMPLEMENT):
        schema = review_schema(
            flow, detail_limit=LIMIT, state=f"{flow.name}.review"
        )
        enum = schema["properties"]["event"]["enum"]
        assert enum == ["PASS", *flow.priority]


@pytest.mark.parametrize(
    "flow", [MAP, IMPLEMENT], ids=["map", "implement"]
)
def test_review_rejects_obsolete_escalate_event(flow):
    value = _core("escalate", "Grenze", None)
    findings = REVIEW_FINDINGS if flow is IMPLEMENT else {}
    with pytest.raises(ReviewContractError, match="event: ungültiger"):
        parse_verdict(
            {**value, **findings}, flow, detail_limit=LIMIT,
            state=f"{flow.name}.review",
        )


def test_implement_accepts_decision_with_all_declared_questions():
    value = _core("decision", "Grenze", None)
    verdict = parse_verdict(
        {**value, **REVIEW_FINDINGS}, IMPLEMENT, detail_limit=LIMIT,
        state="implement.review"
    )
    assert verdict.event == "decision"
    assert IMPLEMENT.verdict(verdict.event) == "NEEDS_DECISION"
    assert set(verdict.answers) == set(IMPLEMENT.review_questions)


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ({"event": "PASS", "detail": ""}, "requirement_ref: fehlt"),
        ({**_core(), "extra": 1}, "extra: unbekanntes Feld"),
        (_core(event="MAYBE"), "event: ungültiger Wert"),
        (_core(detail=5), "detail: falscher Typ"),
        (_core(ref=""), "requirement_ref: muss null oder nichtleer"),
        (_core(ref=1), "requirement_ref: muss null oder nichtleer"),
        (
            _core(detail="  "),
            "detail: Nicht-PASS braucht eine Begruendung",
        ),
        (
            _core("PASS", "", "AC1"),
            "requirement_ref: ist außer bei CHANGES-Ereignissen null",
        ),
    ],
)
def test_invalid_core_names_field_without_raw_value(value, message):
    with pytest.raises(ReviewContractError, match=message) as excinfo:
        parse_verdict(
            value, MAP, detail_limit=LIMIT, state="map.review"
        )
    assert "MAYBE" not in str(excinfo.value)


@pytest.mark.parametrize(
    "raw",
    [
        "PASS",
        "[]",
        "{",
        '"x"',
        'Urteil:\n{"a": 1}',
        '{"a": 1}\nDanke.',
        '```json\n{"a": 1}\n```\nDanke.',
        '```json\n{"a": 1}\n```\n```json\n{"b": 2}\n```',
        '```json\n[1]\n```',
        '```python\n{"a": 1}\n```',
    ],
)
def test_only_a_single_json_object_is_accepted(raw):
    with pytest.raises(ReviewContractError, match="JSON-Objekt"):
        load_json_object(raw)


@pytest.mark.parametrize(
    "raw",
    [
        '{"a": 1}',
        '```json\n{"a": 1}\n```',
        '```\n{"a": 1}\n```',
        '\n  ```json \n{\n  "a": 1\n}\n```\n',
    ],
)
def test_one_enclosing_code_block_is_only_a_wrapper(raw):
    """Nur die Hülle fällt weg; der Inhalt bleibt der Vertrag."""
    assert load_json_object(raw) == {"a": 1}


def test_parse_error_names_kind_and_position_without_raw_text():
    with pytest.raises(ReviewContractError) as excinfo:
        load_json_object('Geheim {"a": 1}')
    message = str(excinfo.value)
    assert "Expecting value, Zeile 1, Spalte 1" in message
    assert "ohne Text davor oder danach" in message
    assert "Geheim" not in message


def test_unwrap_leaves_anything_but_one_block_unchanged():
    two = '```\n{}\n```\n```\n{}\n```'
    assert unwrap_json_fence(two) == two
    assert unwrap_json_fence("Text") == "Text"


@given(
    event=st.sampled_from(MAP.review_events()),
    detail=st.text(max_size=40),
    ref=st.one_of(st.none(), st.sampled_from(["AC1", "AC2", "AC9"])),
)
def test_valid_answers_parse_and_bind_like_the_loop(event, detail, ref):
    """Simulierte Reviewer-Antworten: Gültige Kerne werden angenommen;
    fix ohne passende AC-Referenz wird decision (NEEDS_DECISION), nie
    ein automatischer Auftrag."""
    value = _core(event, detail, ref)
    try:
        verdict = parse_verdict(
            json.loads(json.dumps(value)), MAP, detail_limit=LIMIT,
            state="map.review"
        )
    except ReviewContractError:
        needs_detail = event != "PASS"
        assert (needs_detail and not detail.strip()) or (
            event != "fix" and ref is not None
        )
        return
    bound = bind_requirement(verdict, ("AC1", "AC2"), MAP)
    if event == "fix" and ref not in ("AC1", "AC2"):
        assert bound.event == "decision"
        assert bound.requirement_ref is None
    else:
        assert bound == verdict


def test_split_numbered_criteria():
    text = "1. Erstens\nmehrzeilig\n2. Zweitens\n3. Drittens"
    criteria = split_acceptance_criteria(text)
    assert criteria == ("Erstens\nmehrzeilig", "Zweitens", "Drittens")
    assert criterion_refs(criteria) == ("AC1", "AC2", "AC3")


def test_unnumbered_field_is_one_criterion():
    assert split_acceptance_criteria(" Ein Kriterium. ") == (
        "Ein Kriterium.",
    )


@pytest.mark.parametrize(
    "text", ["1. a\n3. b", "2. a\n3. b", "1. a\n1. b"]
)
def test_gaps_or_duplicates_are_visible_errors(text):
    with pytest.raises(ReviewContractError, match="fortlaufend"):
        split_acceptance_criteria(text)


def test_bind_keeps_bound_changes():
    verdict = ReviewVerdict("fix", "x", "AC2")
    bound = bind_requirement(verdict, ("AC1", "AC2"), MAP)
    assert bound is verdict


def test_detail_limit_is_part_of_the_contract():
    schema = review_schema(MAP, detail_limit=7, state="map.review")
    assert schema["properties"]["detail"]["maxLength"] == 7
    value = {"event": "decision", "detail": "x" * 8,
             "requirement_ref": None}
    with pytest.raises(ReviewContractError) as error:
        parse_verdict(
            value, MAP, detail_limit=7, state="map.review"
        )
    assert str(error.value).startswith("detail: höchstens 7 Zeichen")
    assert "xxx" not in str(error.value)
