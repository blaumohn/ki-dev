"""Sicherheitshalt nach einem fehlgeschlagenen Agentenaufruf."""

import json

import pytest

from ki_dev.adapter.contract import AgentTurnError
from ki_dev.adapter.executors import Effort, TurnResult, TurnStatus
from ki_dev.adapter.mock import MockAnswers
from tests.agent_session_factory import agent_session
from tests.executor_specs import LOCAL
from tests.test_claude_quota import (
    LIMIT,
    RESETS_AT,
    RESETS_ISO,
    Cli,
    adapter,
    five_hour,
    limit_failure,
    rate_limit,
    result_event,
)
from tests.test_runner_cli_package import invoke, profile, writing_mock
from tests.test_runner_cli_package import project as project_fixture
from tests.test_runner_dispatch import _answer
from tests.test_runner_meter import ALL, _rows
from tests.test_runner_meter import _runner as meter_runner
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


# --- Kontolimit des Executors (ki-dev-ablauf-6700.1) ----------------


def _claude_run(tmp_path, *outputs):
    """Echter Claude-Adapter mit neuer Sitzung hinter dem Runner."""
    cli = Cli(*outputs)
    worker = agent_session(
        adapter(tmp_path, cli), None, "model", Effort.LOW, spec=ALL
    )
    review = MockAnswers(LOCAL, [_answer("PASS")])
    executors = {"worker": worker, "review": review}
    return meter_runner(tmp_path, executors), cli


@pytest.mark.parametrize(
    ("lines", "resets"),
    [
        (limit_failure(LIMIT, five_hour(1.0)), RESETS_ISO),
        (limit_failure(LIMIT), "3pm (Europe/Berlin)"),
        (limit_failure(LIMIT, rate_limit(resetsAt=RESETS_AT)),
         "3pm (Europe/Berlin)"),
        (limit_failure(
            "You've hit your weekly limit · resets Mon 9am", five_hour()
        ), "Mon 9am"),
        (limit_failure("You've hit your 5-hour limit"), "unbekannt"),
    ],
)
def test_account_limit_stops_with_reason_and_reset(
    tmp_path, lines, resets
):
    """Kriterien 1 bis 4: Schutzhalt statt paused_interactive."""
    run, _cli = _claude_run(tmp_path, lines)
    result = run.start({})
    assert result["status"] == "stopped"
    assert result["reason"] == (
        "Kontingentreserve erschöpft für worker: Kontolimit des "
        f"Executors erreicht; Zurücksetzung {resets}"
    )
    halts = [
        row["event"] for row in run.store.load_events()
        if row["region"] == "halt"
    ]
    assert halts[-1] == "quota_exhausted"


def test_similar_rate_limit_error_stays_agent_failed(tmp_path):
    """Kriterium 5."""
    run, _cli = _claude_run(
        tmp_path, limit_failure("API Error: 429 rate_limit_error")
    )
    assert run.start({})["status"] == "paused_interactive"


def test_resume_after_account_limit_measures_again(tmp_path):
    """Kriterium 6: die Operation bleibt vorbereitet."""
    def done(stdin):
        answer = json.dumps({"attempt": stdin.split()[-1],
                             "event": "done"})
        return [result_event(answer)]

    run, cli = _claude_run(tmp_path, limit_failure(), done)
    assert run.start({})["status"] == "stopped"
    assert run.model.pending is not None
    assert len(_rows(run, "measured")) == 1

    cli.exit_code = 0
    assert run.resume()["status"] == "finished"
    assert len(cli.calls) == 2
    assert len(_rows(run, "measured")) == 2
