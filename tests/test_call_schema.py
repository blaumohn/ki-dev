"""Gemeinsames Antwortschema für Schreiben und Korrektur."""

import json
from copy import deepcopy

import pytest

from ki_dev.adapter.executors import (
    ClaudeCliAdapter,
    Effort,
    TurnResult,
    TurnStatus,
)
from ki_dev.flow.model import load_flow, parse_flow, read_raw
from ki_dev.flow.review_flow import ReviewFlow
from ki_dev.flow_ops.review.answers import ReviewOps
from ki_dev.flow_ops.review.cli_form import strict_violations
from ki_dev.handoff.package import load_package_ops
from ki_dev.runner import cli
from ki_dev.runner.call_schema import call_schema
from tests.agent_session_factory import agent_session
from tests.executor_specs import LOCAL
from tests.executors.conftest import FakeRunner
from tests.handoff_fixtures import bd as bd
from tests.test_implement_blocked import make_run
from tests.test_runner_cli_package import invoke, profile
from tests.test_runner_cli_package import project as project

PHASES = ["graph", "implement", "investigate", "map", "materialize"]
FORBIDDEN = ("oneOf", "anyOf", "allOf", "enum", "not")
JOINT_EVENTS = ["answer", "blocked", "done", "hold"]


class ScriptedClaude(FakeRunner):
    """Antwortet jedem Modellaufruf wie die Claude-CLI mit der nächsten
    Antwort; die erste Schreibantwort ändert den Arbeitsbaum."""

    def __init__(self, workdir, answers):
        super().__init__()
        self.workdir = workdir
        self.answers = list(answers)
        self.turns = []

    def __call__(self, argv, **kwargs):
        probe = super().__call__(argv, **kwargs)
        if "--json-schema" not in argv:
            return probe
        self.turns.append(tuple(argv))
        (self.workdir / "result.txt").write_text(
            f"Ergebnis {len(self.turns)}\n"
        )
        flag = "--resume" if "--resume" in argv else "--session-id"
        line = {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "result": "",
            "structured_output": self.answers.pop(0),
            "session_id": argv[argv.index(flag) + 1],
            "num_turns": 1,
            "total_cost_usd": 0.1,
            "usage": {
                "input_tokens": 1,
                "output_tokens": 1,
                "cache_read_input_tokens": 0,
                "cache_creation_input_tokens": 0,
            },
            "permission_denials": [],
        }
        return TurnResult(
            TurnStatus.OK, 0, json.dumps(line), "", tuple(argv), 0.0
        )


def _after(argv, flag):
    return argv[argv.index(flag) + 1]


def _verdict(flow, event):
    fix = event == "fix"
    return {
        "event": event,
        "detail": "Befund" if fix else "",
        "requirement_ref": "AC1" if fix else None,
        "answers": dict.fromkeys(flow.review_questions, "geprüft"),
        "observations": [],
    }


def test_claude_gets_identical_schema_for_writing_and_correction(
    tmp_path, project, monkeypatch
):
    flow = load_flow("implement")
    done = {"event": "done", "feedback": None}
    runner = ScriptedClaude(
        project,
        [done, _verdict(flow, "fix"), done, _verdict(flow, "PASS")],
    )
    adapter = ClaudeCliAdapter(
        runner=runner, quota_dir=tmp_path / "quota", environ={}
    )
    agents = {
        role: agent_session(
            adapter, None, "model", Effort.LOW, spec=LOCAL
        )
        for role in ("worker", "review")
    }
    monkeypatch.setattr(cli, "executors", lambda *_a, **_k: agents)
    path = profile(tmp_path, project)
    result = invoke(
        tmp_path, "start", "x-1", "--profile", str(path),
        "--run-id", "schema",
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == "finished"
    writing, _, correction, _ = runner.turns
    sent = _after(writing, "--json-schema")
    assert _after(correction, "--json-schema") == sent
    resumed = _after(correction, "--resume")
    assert resumed == _after(writing, "--session-id")
    assert json.loads(sent)["properties"]["event"]["enum"] == (
        JOINT_EVENTS
    )


@pytest.mark.parametrize("phase", PHASES)
def test_writing_and_correction_share_a_strict_schema(phase):
    flow = load_flow(phase)
    schemas = load_package_ops(flow).output_schemas
    before = deepcopy(dict(schemas))
    writing = call_schema(flow, schemas, phase)
    correction = call_schema(flow, schemas, f"{phase}.correction")
    assert json.dumps(writing) == json.dumps(correction)
    assert writing["properties"]["event"]["enum"] == JOINT_EVENTS
    assert strict_violations(writing) == []
    assert not set(FORBIDDEN) & set(writing)
    assert schemas == before
    assert schemas[f"{phase}.correction"]["properties"]["event"][
        "enum"
    ] == ["blocked", "done"]


@pytest.mark.parametrize("phase", PHASES)
def test_states_without_partner_keep_their_schema(phase):
    flow = load_flow(phase)
    schemas = load_package_ops(flow).output_schemas
    others = set(schemas) - {phase, f"{phase}.correction"}
    assert {f"{phase}.review", f"{phase}.decision"} <= others
    for state in others:
        assert call_schema(flow, schemas, state) is schemas[state]


def test_state_without_schema_gets_none():
    flow = load_flow("implement")
    schemas = load_package_ops(flow).output_schemas
    assert call_schema(flow, schemas, "implement.preflight") is None
    assert call_schema(flow, {}, "implement") is None


@pytest.mark.parametrize(
    ("writing", "correction"), [(100, 200), (200, 100)]
)
def test_joint_schema_takes_the_larger_limit(writing, correction):
    raw = read_raw("graph")
    raw["phase"][0]["feedback"] = {
        "write": writing, "correction": correction,
    }
    flow = parse_flow(raw)
    schemas = ReviewOps(ReviewFlow(flow)).output_schemas
    for state in ("graph", "graph.correction"):
        joint = call_schema(flow, schemas, state)
        assert joint["properties"]["feedback"]["maxLength"] == 200


@pytest.mark.parametrize("value", [True, False])
def test_shared_boolean_field_still_yields_joint_schema(value):
    flow = load_flow("implement")
    schemas = deepcopy(dict(load_package_ops(flow).output_schemas))
    states = ("implement", "implement.correction")
    for state in states:
        schemas[state]["properties"]["extra"] = value
    writing, correction = (
        call_schema(flow, schemas, state) for state in states
    )
    assert json.dumps(writing) == json.dumps(correction)
    assert writing["properties"]["event"]["enum"] == JOINT_EVENTS
    assert writing["properties"]["extra"] is value


def _extra_field(schema):
    schema["properties"]["extra"] = {"type": "string"}


def _boolean_field(schema):
    schema["properties"]["extra"] = True


def _boolean_event(schema):
    schema["properties"]["event"] = True


def _other_type(schema):
    schema["properties"]["feedback"]["type"] = "string"


def _no_limit(schema):
    del schema["properties"]["feedback"]["maxLength"]


def _no_events(schema):
    del schema["properties"]["event"]["enum"]


@pytest.mark.parametrize(
    "change",
    [
        _extra_field, _boolean_field, _boolean_event, _other_type,
        _no_limit, _no_events,
    ],
)
def test_incompatible_group_keeps_each_own_schema(change):
    flow = load_flow("implement")
    schemas = deepcopy(dict(load_package_ops(flow).output_schemas))
    change(schemas["implement.correction"])
    before = deepcopy(schemas)
    for state in ("implement", "implement.correction"):
        assert call_schema(flow, schemas, state) is schemas[state]
    assert schemas == before


@pytest.mark.parametrize("event", ["answer", "hold"])
def test_joint_event_stays_protocol_error(tmp_path, event):
    run, worker, reviewer, checked, _ = make_run(
        tmp_path, {"event": event, "feedback": "Text"}
    )
    counters = {"rounds": 1, "attempts": 2, "failed_corrections": 1}
    verdict = {
        "event": "fix", "detail": "Befund", "requirement_ref": "AC1",
    }
    result = run.start(
        {"verdict": verdict, **counters}, "implement.correction",
        limits={"run": {"protocol_attempts": 1}},
    )
    assert result["state"] == "implement.correction"
    assert "Protokollfehler" in result["reason"]
    assert {key: result["data"][key] for key in counters} == counters
    assert len(worker.prompts) == 1
    assert reviewer.prompts == checked == []
