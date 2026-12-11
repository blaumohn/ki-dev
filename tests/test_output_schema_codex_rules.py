"""Schnittstellenregeln für alle Antwortschemata der Agentenaufrufe."""

from pathlib import Path

import pytest

from ki_dev.flow.model import load_flow
from ki_dev.flow_ops.review.write_answer import read_write, write_schema
from ki_dev.handoff.package import AnswerError, load_package_ops
from ki_dev.runner.call_schema import role_of

FLOW_DIR = Path(__file__).resolve().parents[1] / "src/ki_dev/flow"
FORBIDDEN = ("oneOf", "anyOf", "allOf", "enum", "not")


def check_codex_schema(flow, state, schema):
    assert schema.get("type") == "object", f"{flow}: {state}: type"
    for key in FORBIDDEN:
        assert key not in schema, f"{flow}: {state}: {key}"


@pytest.mark.parametrize("path", sorted(FLOW_DIR.glob("*.toml")))
def test_all_agent_output_schemas_follow_codex_rules(path):
    flow = load_flow(path.stem)
    schemas = load_package_ops(flow).output_schemas
    states = [
        state for state in flow.states.values()
        if role_of(flow, state.id) is not None
        and any(
            op.turn is not None and op.do not in flow.bindings
            for op in state.operations
        )
    ]
    assert states, f"{flow.name}: kein Agentenaufruf"
    for state in states:
        check_codex_schema(flow.name, state.id, schemas[state.id])


def test_check_reports_flow_state_and_forbidden_key():
    with pytest.raises(AssertionError, match="ablauf: zustand: anyOf"):
        check_codex_schema("ablauf", "zustand", {
            "type": "object", "anyOf": [],
        })


def test_writer_reader_requires_feedback_for_blocked():
    schema = write_schema(load_flow("implement"), "implement")
    with pytest.raises(AnswerError, match="feedback"):
        read_write('{"event": "blocked", "feedback": null}', schema)
    assert read_write(
        '{"event": "done", "feedback": null}', schema
    ) == ({"feedback": None, "decision_text": None}, "done")
