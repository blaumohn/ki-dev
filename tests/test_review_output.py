from __future__ import annotations

import json
from pathlib import Path

import pytest

from ki_dev.flow.review_flow import load_review_flow
from ki_dev.ops.checks.options import CONTROL_SCHEMA
from ki_dev.review_decision import (
    DEFAULT_REVIEW_DETAIL_MAX_CHARS as LIMIT,
)
from ki_dev.runner.review_output import (
    AgentProtocolError,
    parse_planning_answer,
)

FLOW = load_review_flow("implement").flow
FINDINGS = {
    "answers": dict.fromkeys(FLOW.review_questions, "geprüft"),
    "observations": [],
}


def _parse(raw):
    return parse_planning_answer(
        raw, FLOW, ["AC1", "AC2"], CONTROL_SCHEMA, lambda *_: None,
        detail_limit=LIMIT, state="implement.review",
    ).verdict


def _raw(**fields):
    return json.dumps({
        "event": "PASS", "detail": "", "requirement_ref": None,
        **FINDINGS, **fields,
    })


@pytest.mark.parametrize("action", ["fix", "PASS", "decision"])
def test_every_review_action_is_typed(action):
    detail = "" if action == "PASS" else "Begründung"
    ref = "AC1" if action == "fix" else None
    assert _parse(_raw(event=action, detail=detail,
                       requirement_ref=ref)).event == action


@pytest.mark.parametrize(
    "payload",
    [
        "PASS",
        _raw(event="MAYBE"),
        json.dumps({"event": "PASS", **FINDINGS}),
        _raw(requirement_ref="AC1"),
        _raw(event="fix", detail="x", requirement_ref=""),
        _raw(event="fix", detail="x", requirement_ref=1),
        _raw(run_id="other"),
        _raw(round_id=2),
        _raw(round_id=True),
    ],
)
def test_invalid_review_decisions_are_rejected(payload):
    with pytest.raises(AgentProtocolError) as caught:
        _parse(payload)
    assert "answers" not in str(caught.value)


@pytest.mark.parametrize("ref", [None, "AC9"])
def test_unbound_changes_become_decision(ref):
    verdict = _parse(_raw(event="fix", detail="Fehler",
                          requirement_ref=ref))
    assert verdict.event == "decision"
    assert verdict.requirement_ref is None
    assert "Fehler" in verdict.detail


def test_known_reference_and_pass_are_preserved():
    verdict = _parse(_raw(event="fix", detail="Fehler",
                          requirement_ref="AC1"))
    assert (verdict.event, verdict.requirement_ref) == ("fix", "AC1")
    assert _parse(_raw()).event == "PASS"


def test_replay_of_live_answers_in_code_blocks():
    path = Path(__file__).parent / "golden/review/haiku-codeblock.json"
    answers = json.loads(path.read_text(encoding="utf-8"))["antworten"]
    converted = []
    for raw in answers:
        assert raw.startswith("```json\n")
        value = json.loads(raw.removeprefix("```json\n")
                           .removesuffix("\n```"))
        del value["run_id"], value["round_id"]
        body = json.dumps(value | FINDINGS)
        converted.append(f"```json\n{body}\n```")
    with pytest.raises(AgentProtocolError, match="requirement_ref"):
        _parse(converted[0])
    assert [(_parse(raw).event, _parse(raw).requirement_ref)
            for raw in converted[1:]] == [
        ("decision", None), ("decision", None),
        ("decision", None), ("fix", "AC2"),
    ]


def test_build_handoff_refers_to_bead_for_acceptance_criteria():
    from ki_dev.ops.context.bead_input import BeadInput
    from tests.turn_helpers import render_handoff

    issue = BeadInput(
        id="x-1", title="Titel", description="Auftrag",
        design="Entwurf",
        acceptance_criteria=(
            "1. Ausgabe ist deterministisch\n"
            "2. [error] Kein Netzwerkzugriff"
        ),
    )
    message = render_handoff(issue, "implement", relay=True)
    assert "Bead: x-1" in message
    assert "bd show BEAD_ID" in message
