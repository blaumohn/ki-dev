"""Entscheidung des Menschen in der Antwort am Halt (2bgu.9).

Am Halt ``blocked`` und ``decision`` trägt die Antwort ``correct`` den
Entscheidungstext; nur die eine Folgeübergabe nennt ihn.
"""

import copy
import json
from pathlib import Path

import pytest

from ki_dev.flow.binding import validate
from ki_dev.flow.model import FlowError, load_flow, parse_flow, read_raw
from ki_dev.flow.review_flow import ReviewFlow
from ki_dev.flow_ops.review.answers import ReviewOps
from ki_dev.flow_ops.review.decision_answer import read_decision
from ki_dev.flow_ops.review.write_answer import phase_feedback_limit
from ki_dev.handoff.package import AnswerError
from ki_dev.ops.context.blocks import BLOCKS
from ki_dev.runner.session_handoff import answer_commands
from tests.test_implement_decisions import _prompts
from tests.test_review_findings import _core
from tests.test_runner_cli_package import invoke, profile
from tests.test_runner_cli_package import project as project_fixture
from tests.test_runner_cli_resume import start, store
from tests.test_runner_history_human import _agents, _continue

FLOWS = ("implement", "investigate", "map", "graph", "materialize")
NEXT = "ki-dev -f implement resume r7 --answer ANTWORT_JSON"
OLD_HINT = "steht im Bead"


@pytest.fixture
def project(tmp_path, monkeypatch):
    return project_fixture.__wrapped__(tmp_path, monkeypatch)


def _correct(text):
    return json.dumps({"event": "correct", "decision_text": text})


def _halted(tmp_path, project, monkeypatch, workers, reviews, state):
    _agents(monkeypatch, workers, reviews)
    assert start(tmp_path, profile(tmp_path, project))["state"] == state


def test_decision_text_reaches_correction_only_once(
    tmp_path, project, monkeypatch,
):
    _halted(tmp_path, project, monkeypatch, [{}, {}, {}], [
        _core(event="decision", detail="AC2 widerspricht dem Test"),
        _core(event="fix", detail="Test", requirement_ref="AC1"),
        _core(),
    ], "implement.decision")
    result = _continue(
        tmp_path, "--answer", _correct("Variante B\nohne Migration"),
    )
    assert result["status"] == "finished"
    write, decided, later = _prompts(tmp_path, "worker")
    assert (
        "Entscheidung des Menschen:\n| Variante B\n| ohne Migration"
        in decided
    )
    assert OLD_HINT not in decided
    assert "Variante B" not in later
    assert all(
        "Variante B" not in prompt
        for prompt in _prompts(tmp_path, "review")
    )
    data = store(tmp_path).load_record()["data"]
    assert data["decision_text"] is None


def test_blocked_correct_hands_decision_to_writing_session(
    tmp_path, project, monkeypatch,
):
    _halted(tmp_path, project, monkeypatch, [
        {"event": "blocked", "feedback": "Darf AC2 geändert werden?"},
        {},
    ], [_core()], "implement.blocked")
    result = _continue(tmp_path, "--answer", _correct("AC2 bleibt"))
    assert result["status"] == "finished"
    again = _prompts(tmp_path, "worker")[1]
    assert "Entscheidung des Menschen:\n| AC2 bleibt" in again
    assert OLD_HINT not in again
    (review,) = _prompts(tmp_path, "review")
    assert "AC2 bleibt" not in review


def test_second_decision_replaces_the_first(
    tmp_path, project, monkeypatch,
):
    _halted(tmp_path, project, monkeypatch, [{}, {}, {}], [
        _core(event="decision", detail="Erste Frage"),
        _core(event="decision", detail="Zweite Frage"),
        _core(),
    ], "implement.decision")
    first = _continue(tmp_path, "--answer", _correct("Erste Antwort"))
    assert first["state"] == "implement.decision"
    result = _continue(tmp_path, "--answer", _correct("Zweite Antwort"))
    assert result["status"] == "finished"
    second = _prompts(tmp_path, "worker")[2]
    assert "| Zweite Antwort" in second
    assert "Erste Antwort" not in second


def _rejected(tmp_path, answer):
    before = len(_prompts(tmp_path, "worker"))
    result = invoke(tmp_path, "resume", "r7", "--answer", answer)
    assert result.exit_code != 0
    assert "implement.decision.decision_text: " in result.output
    state = store(tmp_path).load_record()["state"]
    assert state == "implement.decision"
    assert len(_prompts(tmp_path, "worker")) == before
    return result.output


@pytest.mark.parametrize(
    "answer",
    [
        '{"event":"correct"}',
        _correct("   "),
        _correct("GEHEIM " * 2000),
        json.dumps({"event": "accept", "decision_text": "GEHEIM"}),
        json.dumps({"event": "source", "decision_text": "GEHEIM"}),
    ],
)
def test_invalid_decision_answer_keeps_the_halt(
    tmp_path, project, monkeypatch, answer,
):
    _halted(tmp_path, project, monkeypatch, [{}, {}], [
        _core(event="decision", detail="Frage"), _core(),
    ], "implement.decision")
    output = _rejected(tmp_path, answer)
    assert "GEHEIM" not in output
    assert _continue(
        tmp_path, "--answer", _correct("Jetzt gültig"),
    )["status"] == "finished"


@pytest.mark.parametrize("name", FLOWS)
def test_limit_is_the_phase_feedback_limit(name):
    flow = load_flow(name)
    ops = ReviewOps(ReviewFlow(flow))
    for state in (f"{name}.decision", f"{name}.blocked"):
        schema = ops.output_schemas[state]
        limit = phase_feedback_limit(flow, state)
        update, event = read_decision(
            _correct("x" * limit), schema, state
        )
        assert update == {"decision_text": "x" * limit}
        assert event == "correct"
        with pytest.raises(AnswerError, match="decision_text: max"):
            read_decision(
                _correct("x" * (limit + 1)), schema, state
            )


@pytest.mark.parametrize("name", FLOWS)
def test_shown_examples_pass_the_answer_check(name):
    ops = ReviewOps(ReviewFlow(load_flow(name)))
    for state in (f"{name}.decision", f"{name}.blocked"):
        schema = ops.output_schemas[state]
        commands = answer_commands(NEXT, schema)
        assert any("decision_text" in c for c in commands)
        for command in commands:
            answer = command.split(" --answer ", 1)[1].strip("'")
            value = json.loads(answer)
            validate(value, schema, state, property_paths=True)
            read_decision(answer, schema, state)


def _flows_without_correct():
    for name in FLOWS:
        flow = load_flow(name)
        ops = ReviewOps(ReviewFlow(flow))
        for state, schema in ops.output_schemas.items():
            events = schema["properties"]["event"].get("enum", [])
            if events and "correct" not in events:
                yield state, flow, schema


def test_halts_without_correct_never_name_decision_text():
    seen = set()
    for state, flow, schema in _flows_without_correct():
        if flow.state(state).kind in {"source", "final_mismatch"}:
            seen.add(flow.state(state).kind)
        assert "decision_text" not in json.dumps(schema)
        assert all(
            "decision_text" not in command
            for command in answer_commands(NEXT, schema)
        )
    assert seen == {"source", "final_mismatch"}


def test_decision_bead_is_gone():
    assert "decision_bead" not in BLOCKS
    assert "human_decision" in BLOCKS
    root = Path(__file__).parents[1]
    turns = root / "src/ki_dev/flow/templates/turns"
    assert not (turns / "decision-bead.txt").exists()
    raw = copy.deepcopy(read_raw("implement"))
    raw["phase"][0]["context"]["write"].append({"use": "decision_bead"})
    with pytest.raises(FlowError, match="unbekannte Kontextbausteine"):
        parse_flow(raw)
