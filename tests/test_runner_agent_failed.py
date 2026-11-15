"""Sicherheitshalt nach einem fehlgeschlagenen Agentenaufruf."""

import json

import pytest

from ki_dev.adapter.contract import AgentTurnError
from ki_dev.adapter.executors import TurnResult, TurnStatus
from ki_dev.adapter.mock import MockAnswers
from tests.test_runner_cli_package import invoke, profile, writing_mock
from tests.test_runner_cli_package import project as project_fixture
from tests.test_runner_safety import _failing_runner


@pytest.fixture
def project(tmp_path, monkeypatch):
    return project_fixture.__wrapped__(tmp_path, monkeypatch)


@pytest.mark.parametrize("role", ["worker", "review"])
def test_agent_failure_stays_paused_without_answer(tmp_path, role):
    run, agent = _failing_runner(tmp_path, role)

    result = run.start({}, limits={"run": {"process_retries": 3}})
    assert result["status"] == "paused_interactive"
    assert len(agent.prompts) == 1

    assert run.resume()["status"] == "paused_interactive"
    assert len(agent.prompts) == 1


def test_cli_resume_without_answer_rejects_agent_retry(
    tmp_path, project, monkeypatch,
):
    calls = writing_mock(monkeypatch, metered=True)
    attempts = []

    def fail(self, request):
        attempts.append(request)
        self.last_result = TurnResult(
            TurnStatus.NONZERO_EXIT, 1, "", "", (), 1.0,
            error="Agentenfehler",
        )
        raise AgentTurnError(self.last_result)

    monkeypatch.setattr(MockAnswers, "ask", fail)
    path = profile(tmp_path, project)
    started = invoke(tmp_path, "start", "x-1", "--profile", str(path),
                     "--run-id", "r7")
    assert started.exit_code == 0, started.output
    assert json.loads(started.stdout)["status"] == "paused_interactive"
    assert len(attempts) == 1

    resumed = invoke(tmp_path, "resume", "r7")
    assert resumed.exit_code == 2
    assert "--answer" in resumed.output
    assert len(attempts) == 1
    assert calls == []
