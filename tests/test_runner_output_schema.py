"""Antwortform und Zugriff vom Paket bis zum Executor-Turn."""

import json

import pytest

from ki_dev.adapter.executors import (
    Access,
    Effort,
    TurnResult,
    TurnStatus,
)
from ki_dev.flow.model import FlowError, load_flow
from ki_dev.flow_ops.review.answers import ReviewOps
from ki_dev.handoff.package import load_package_ops
from ki_dev.review_decision import (
    DEFAULT_REVIEW_DETAIL_MAX_CHARS as LIMIT,
)
from ki_dev.review_decision import (
    cli_schema,
)
from ki_dev.runner import cli
from tests.agent_session_factory import agent_session
from tests.executor_specs import LOCAL
from tests.test_runner_cli_package import invoke, profile
from tests.test_runner_cli_package import project as project


class RecordingExecutor:
    locks_subagents = False
    answer_schema_cached = False

    def __init__(self, flow):
        self.requests = []
        self.flow = flow

    def send_turn(self, request):
        self.requests.append(request)
        if request.access == Access.WRITE:
            # Der Vorlauf braucht eine wirksame Änderung.
            (request.workdir / "result.txt").write_text("Ergebnis\n")
        if "detail" in request.output_schema["properties"]:
            answer = {
                "event": "PASS", "detail": "",
                "requirement_ref": None,
                "answers": dict.fromkeys(
                    self.flow.review_questions, "geprüft"
                ),
                "observations": [],
            }
        else:
            answer = {"event": "done", "feedback": None}
        return TurnResult(
            TurnStatus.OK, 0, json.dumps(answer), "", (), 0.0,
            session_id="recorded",
        )


def test_package_passes_schema_and_access_to_executor(
    tmp_path, project, monkeypatch
):
    flow = load_flow("implement")
    executor = RecordingExecutor(flow)
    agent = agent_session(
        executor, None, "model", Effort.LOW, spec=LOCAL
    )
    monkeypatch.setattr(
        cli, "executors",
        lambda *_a, **_k: {"worker": agent, "review": agent},
    )
    path = profile(tmp_path, project)
    result = invoke(
        tmp_path, "start", "x-1", "--profile", str(path),
        "--run-id", "schema",
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == "finished"
    writing, reviewing = executor.requests
    assert writing.access == Access.WRITE
    schemas = load_package_ops(flow).output_schemas
    assert writing.output_schema == schemas["implement"]
    assert reviewing.access == Access.READ
    assert reviewing.output_schema == cli_schema(
        flow, LIMIT, "implement.review"
    )
    assert reviewing.session_id == "recorded"
    assert writing.workdir == reviewing.workdir == project


@pytest.mark.parametrize("schema", [None, {}, {"type": "invalid"}])
def test_missing_or_invalid_schema_fails_when_loading(
    monkeypatch, schema
):
    flow = load_flow("implement")
    schemas = dict(load_package_ops(flow).output_schemas)
    schemas["implement.review"] = schema
    monkeypatch.setattr(ReviewOps, "output_schemas", schemas)
    with pytest.raises(
        FlowError, match="implement.review: Antwortschema"
    ):
        load_package_ops(flow)


def test_missing_schema_stops_cli_before_executor(
    tmp_path, project, monkeypatch
):
    flow = load_flow("implement")
    schemas = dict(load_package_ops(flow).output_schemas)
    del schemas["implement.review"]
    monkeypatch.setattr(ReviewOps, "output_schemas", schemas)

    def forbidden(*_args, **_kwargs):
        pytest.fail("Ohne Antwortschema darf kein Executor starten")

    monkeypatch.setattr(cli, "executors", forbidden)
    path = profile(tmp_path, project)
    # Das Paket scheitert schon beim Aufbau der Befehle; ``run_flow``
    # meldet das als „Ablauffehler:“ mit Exit 2.
    with pytest.raises(
        FlowError, match="implement.review: Antwortschema fehlt"
    ):
        invoke(
            tmp_path, "start", "x-1", "--profile", str(path),
            "--run-id", "missing-schema",
        )
    assert not (tmp_path / "runs").exists()
