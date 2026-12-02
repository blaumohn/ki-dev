"""Antworthülle des Planungsablaufs neben der des Umsetzungsablaufs
(ki-dev-ablauf-qu7.3): beide umhüllen denselben Urteilskern."""

from __future__ import annotations

import json

import pytest

from ki_dev.flow.review_flow import load_review_flow
from ki_dev.ops.checks.options import CONTROL_SCHEMA, check_control
from ki_dev.review_decision import (
    DEFAULT_REVIEW_DETAIL_MAX_CHARS as LIMIT,
)
from ki_dev.review_decision import (
    ReviewContractError,
)
from ki_dev.runner.review_output import (
    AgentProtocolError,
    parse_planning_answer,
)
from tests.turn_helpers import REVIEW_FINDINGS as LEGACY_REVIEW_FINDINGS

FLOW = load_review_flow("implement").flow
REFS = ["AC1", "AC2"]
REVIEW_FINDINGS = {
    **LEGACY_REVIEW_FINDINGS,
    "answers": {
        **LEGACY_REVIEW_FINDINGS["answers"],
        "out_of_scope": "nichts gefunden",
    },
}


def _raw(**fields) -> str:
    value = {
        "event": "PASS",
        "detail": "",
        "requirement_ref": None,
        **REVIEW_FINDINGS,
    }
    return json.dumps(value | fields)


def _accept(_verdict, _extras) -> None:
    """Prüfung, die alles annimmt."""


def _parse(raw: str, check=_accept):
    return parse_planning_answer(
        raw, FLOW, REFS, CONTROL_SCHEMA, check,
        detail_limit=LIMIT, state="implement.review",
    )


def test_answer_carries_verdict():
    answer = _parse(_raw())
    assert answer.verdict.event == "PASS"
    assert answer.extras == REVIEW_FINDINGS


def test_attempt_is_refused():
    with pytest.raises(
        AgentProtocolError, match="attempt: unbekanntes Feld"
    ):
        _parse(_raw(attempt="x-1:1"))


def test_unknown_field_is_refused_like_in_the_core():
    with pytest.raises(AgentProtocolError, match="unbekanntes Feld"):
        _parse(_raw(x=1))


def test_changes_is_bound_to_a_criterion_or_becomes_a_decision():
    bound = _parse(
        _raw(event="fix", detail="d", requirement_ref="AC2")
    )
    assert (bound.verdict.event, bound.verdict.requirement_ref) == (
        "fix",
        "AC2",
    )
    unbound = _parse(
        _raw(event="fix", detail="d", requirement_ref="AC9")
    )
    assert unbound.verdict.event == "decision"


def test_extras_reach_the_plugged_check():
    seen = []

    def check(verdict, extras):
        seen.append((verdict.event, dict(extras)))

    answer = _parse(
        _raw(event="decision", detail="d", preflight_skip={"a": "b"}),
        check,
    )
    extras = REVIEW_FINDINGS | {"preflight_skip": {"a": "b"}}
    assert seen == [("decision", extras)]
    assert answer.extras == extras


def test_check_failures_become_protocol_errors():
    def check(_verdict, _extras):
        raise ReviewContractError("Prüfung gescheitert")

    with pytest.raises(AgentProtocolError, match="Prüfung gescheitert"):
        _parse(_raw(), check)


def test_control_with_pass_is_ignored_without_reading_the_config():
    def never():
        raise AssertionError("Konfiguration darf nicht geladen werden")

    answer = _parse(_raw())
    check_control(
        answer.verdict, {"preflight_args": {"tests": "-x"}}, never
    )
    check_control(answer.verdict, {}, never)


