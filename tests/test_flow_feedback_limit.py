"""Phasengrenzen und Protokollfehler abgeschnittener Antworten."""

import json

import pytest

from ki_dev.adapter.mock import MockAnswers
from ki_dev.flow.model import FlowError, load_flow, parse_flow, read_raw
from ki_dev.flow.review_flow import ReviewFlow
from ki_dev.flow_ops.review.answers import ReviewOps
from ki_dev.flow_ops.review.write_answer import (
    read_write,
    review_detail_limit,
    write_schema,
)
from ki_dev.handoff.package import AnswerError, Call
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.context.turn_input import TurnInput
from ki_dev.review_decision import DEFAULT_REVIEW_DETAIL_MAX_CHARS
from ki_dev.run_store import RunStore
from ki_dev.runner.dispatch import Dispatch
from ki_dev.runner.handoff import Handoff
from ki_dev.runner.protocol import ProtocolError
from tests.executor_specs import LOCAL


def project(root, *, feedback=42, base=5000):
    (root / "pyproject.toml").write_text(
        f"[tool.ki-dev.handoff]\nfeedback_max_chars = {feedback}\n"
        f"base_max_chars = {base}\n"
    )


@pytest.mark.parametrize("strict", [False, True])
def test_phase_limit_applies_to_write_and_correction(
    tmp_path, monkeypatch, strict
):
    project(tmp_path)
    monkeypatch.chdir(tmp_path)
    flow = load_flow("investigate")
    for state in ("investigate", "investigate.correction"):
        schema = write_schema(flow, state, strict=strict)
        assert schema["properties"]["feedback"]["maxLength"] == 2000
        payload = {"feedback": "ä" * 2000, "event": "done"}
        assert read_write(json.dumps(payload), schema)[0] == {
            "feedback": payload["feedback"], "decision_text": None,
        }
        payload["feedback"] += "x"
        with pytest.raises(AnswerError, match="feedback: maxLength"):
            read_write(json.dumps(payload), schema)


@pytest.mark.parametrize("state", ["cut", "cut.correction"])
def test_materialize_cut_limits_write_feedback(
    tmp_path, monkeypatch, state
):
    monkeypatch.chdir(tmp_path)
    schema = write_schema(load_flow("materialize"), state)
    assert schema["properties"]["feedback"]["maxLength"] == 1000


def test_materialize_cut_review_detail_keeps_default():
    assert (
        review_detail_limit(load_flow("materialize"), "cut.review")
        == DEFAULT_REVIEW_DETAIL_MAX_CHARS
    )


def test_missing_phase_limit_uses_project_value(tmp_path, monkeypatch):
    project(tmp_path)
    monkeypatch.chdir(tmp_path)
    flow = load_flow("implement")
    assert (
        write_schema(flow, "implement")["properties"]["feedback"][
            "maxLength"
        ]
        == 42
    )


@pytest.mark.parametrize(
    "value", ["secret", None, True, 0, -1, 2000.0, [], {}]
)
def test_invalid_phase_limit_fails_loading(
    tmp_path, monkeypatch, value
):
    monkeypatch.chdir(tmp_path)
    raw = read_raw("investigate")
    raw["phase"][0]["feedback"]["write"] = value
    with pytest.raises(FlowError) as error:
        parse_flow(raw)
    message = str(error.value)
    assert "investigate.toml" in message
    assert "Phase investigate" in message
    assert "feedback" in message
    assert "secret" not in message


@pytest.mark.parametrize("base", [1999, 2000])
def test_phase_limit_must_be_below_base(tmp_path, monkeypatch, base):
    project(tmp_path, base=base)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(FlowError) as error:
        load_flow("investigate")
    message = str(error.value)
    assert "investigate.toml" in message
    assert "Phase investigate" in message
    assert "Phasengrenze 2000" in message
    assert f"base_max_chars {base}" in message


def test_phase_limit_uses_configured_base(tmp_path, monkeypatch):
    project(tmp_path, base=6001)
    monkeypatch.chdir(tmp_path)
    raw = read_raw("investigate")
    raw["phase"][0]["feedback"]["write"] = 6000
    assert (
        write_schema(parse_flow(raw), "investigate")["properties"][
            "feedback"
        ]["maxLength"]
        == 6000
    )


@pytest.mark.parametrize(
    "state", ["investigate.review", "investigate.correction"]
)
def test_followup_uses_phase_limit(tmp_path, monkeypatch, state):
    monkeypatch.chdir(tmp_path)
    flow = load_flow("investigate")
    ops = ReviewOps(ReviewFlow(flow))
    subject = ops.subject(
        TurnInput(BeadInput(id="x-1"), flow, state, relay=True,
        subagents_locked=False),
        {"finding": "Korrigieren", "feedback": "ä" * 2000},
        (),
    )
    assert subject.feedback_limit == 2000
    assert subject.feedback == "ä" * 2000


@pytest.mark.parametrize(
    "state, field",
    [
        ("investigate", "feedback"),
        ("investigate.correction", "feedback"),
        ("investigate.review", "detail"),
    ],
)
@pytest.mark.parametrize("escaped", [False, True])
def test_null_character_is_protocol_error(
    tmp_path, monkeypatch, state, field, escaped
):
    monkeypatch.chdir(tmp_path)
    flow = load_flow("investigate")
    ops = ReviewOps(ReviewFlow(flow))
    raw = json.dumps({field: "Befund\x00"})
    if not escaped:
        raw = raw.replace(r"\u0000", "\x00")
    dispatch = Dispatch(
        flow,
        {
            "worker": MockAnswers(LOCAL, [raw]),
            "review": MockAnswers(LOCAL, [raw]),
        },
        render=lambda _: "Untersuchen",
        read=lambda handoff, answer: ops.read(
            Call(BeadInput(id="x-1")), handoff, answer
        ),
        workdir=tmp_path,
        store=RunStore(tmp_path / "runs", "null-answer"),
    )
    with pytest.raises(ProtocolError, match="Antwort abgeschnitten"):
        dispatch(Handoff(state, "attempt", {}, operation="ask"))


@pytest.mark.parametrize("value", [5000, 6000, 0, 1500.0, "secret"])
def test_invalid_review_limit_fails_loading(
    tmp_path, monkeypatch, value
):
    project(tmp_path)
    monkeypatch.chdir(tmp_path)
    raw = read_raw("investigate")
    raw["phase"][0]["feedback"]["review"] = value
    with pytest.raises(FlowError) as error:
        parse_flow(raw)
    message = str(error.value)
    assert "feedback.review" in message
    assert "secret" not in message
