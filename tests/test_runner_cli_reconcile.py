"""CLI-Abgleich unterbrochener Übergaben."""

import json

import pytest

from ki_dev.adapter.contract import AgentTurnError
from ki_dev.adapter.executors import TurnResult, TurnStatus
from ki_dev.adapter.mock import MockAnswers
from ki_dev.run_store import RunStore
from tests.test_runner_cli_package import invoke, profile, writing_mock
from tests.test_runner_cli_package import project as project_fixture
from tests.test_runner_dispatch_budget import USAGE, _event


@pytest.fixture
def project(tmp_path, monkeypatch):
    return project_fixture.__wrapped__(tmp_path, monkeypatch)


def aborted(tmp_path, project, monkeypatch):
    """Start, den ein KeyboardInterrupt im Executor beendet."""
    calls = writing_mock(monkeypatch, metered=True)
    normal = MockAnswers.ask

    def crash(self, request):
        monkeypatch.setattr(MockAnswers, "ask", normal)
        raise KeyboardInterrupt()

    monkeypatch.setattr(MockAnswers, "ask", crash)
    path = profile(tmp_path, project)
    invoke(tmp_path, "start", "x-1", "--profile", str(path),
           "--run-id", "r7")
    return calls


def interrupted(tmp_path, project, monkeypatch):
    calls = aborted(tmp_path, project, monkeypatch)
    result = invoke(tmp_path, "resume", "r7")
    assert json.loads(result.stdout)["status"] == "uncertain"
    result = invoke(tmp_path, "resume", "r7")
    assert "--reconcile-result" in result.output
    return calls, RunStore(tmp_path / "runs", "r7")


def test_reconcile_books_and_continues(tmp_path, project, monkeypatch):
    calls, store = interrupted(tmp_path, project, monkeypatch)
    call_id = store.load_record()["pending"]["call_id"]
    (project / "result.txt").write_text("Ergebnis\n")
    artifact = tmp_path / "result.json"
    artifact.write_text(json.dumps({
        "event": "done", "update": {}, "usage": USAGE,
    }))
    result = invoke(tmp_path, "resume", "r7", "--reconcile-result",
                    str(artifact))
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == "finished"
    booked = store.run_dir / "calls" / f"{call_id}-result.json"
    assert json.loads(booked.read_text())["usage"] == USAGE
    assert len(calls) == 1  # Review, kein erneuter Worker-Aufruf


@pytest.mark.parametrize("content,field", [
    ('{"event":"done","update":{}}', "usage"),
    ('{', "result.json"),
    ('{"event":1,"update":{},"usage":{}}', "answer.event"),
    (json.dumps({"event": "done", "update": {},
                 "usage": {**USAGE, "output_tokens": -1}}),
     "output_tokens"),
])
def test_invalid_result_preserves_uncertain(
    tmp_path, project, monkeypatch, content, field,
):
    _, store = interrupted(tmp_path, project, monkeypatch)
    before = store.record_path.read_bytes()
    artifact = tmp_path / "result.json"
    artifact.write_text(content)
    result = invoke(tmp_path, "resume", "r7", "--reconcile-result",
                    str(artifact))
    assert result.exit_code != 0
    assert field in result.output
    assert store.record_path.read_bytes() == before
    assert not list((store.run_dir / "calls").glob("*-result.json"))


@pytest.mark.parametrize("constant", ["NaN", "Infinity", "-Infinity"])
def test_invalid_json_constants_preserve_uncertain(
    tmp_path, project, monkeypatch, constant,
):
    _, store = interrupted(tmp_path, project, monkeypatch)
    before = store.record_path.read_bytes()
    artifact = tmp_path / "result.json"
    artifact.write_text(
        '{"event":"done","update":{"probe":' + constant + '},'
        '"usage":' + json.dumps(USAGE) + '}'
    )
    result = invoke(tmp_path, "resume", "r7", "--reconcile-result",
                    str(artifact))
    assert result.exit_code != 0
    assert "result.json" in result.output
    assert constant in result.output
    assert store.record_path.read_bytes() == before
    assert store.load_record()["status"] == "uncertain"
    assert not list((store.run_dir / "calls").glob("*-result.json"))


def test_invalid_result_path_is_not_wrapped(
    tmp_path, project, monkeypatch,
):
    interrupted(tmp_path, project, monkeypatch)
    directory = tmp_path / ("a" * 120)
    directory.mkdir()
    artifact = directory / "result.json"
    artifact.write_text("{")
    monkeypatch.setenv("COLUMNS", "40")

    result = invoke(tmp_path, "resume", "r7", "--reconcile-result",
                    str(artifact))

    assert result.exit_code != 0
    assert str(artifact) in result.output.splitlines()[-1]


def test_reconcile_without_pending_operation(
    tmp_path, project, monkeypatch,
):
    writing_mock(monkeypatch)
    path = profile(tmp_path, project)
    invoke(tmp_path, "start", "x-1", "--profile", str(path),
           "--run-id", "r7")
    result = invoke(tmp_path, "resume", "r7", "--reconcile-result",
                    str(tmp_path / "missing.json"))
    assert result.exit_code != 0
    assert "Lauf wartet nicht auf einen Abgleich" in result.output


def test_timeout_books_usage_and_needs_no_reconcile(
    tmp_path, project, monkeypatch,
):
    calls = writing_mock(monkeypatch, metered=True)
    normal = MockAnswers.ask

    def timeout(self, request):
        monkeypatch.setattr(MockAnswers, "ask", normal)
        self.last_result = TurnResult(
            TurnStatus.TIMEOUT, None, "", "", (), 1.0,
            usage=USAGE, usage_event=_event(),
        )
        raise AgentTurnError(self.last_result)

    monkeypatch.setattr(MockAnswers, "ask", timeout)
    path = profile(tmp_path, project)
    result = invoke(tmp_path, "start", "x-1", "--profile", str(path),
                    "--run-id", "r7")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == "paused_interactive"
    assert calls == []
    blocked = invoke(tmp_path, "resume", "r7")
    assert blocked.exit_code != 0
    assert "--answer" in blocked.output
    assert calls == []
    result = invoke(
        tmp_path, "resume", "r7", "--answer", "Erneut starten"
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == "finished"
    store = RunStore(tmp_path / "runs", "r7")
    results = [json.loads(p.read_text()) for p in
               (store.run_dir / "calls").glob("*-result.json")]
    assert any(r["status"] == "timeout" and r["usage"] == USAGE
               for r in results)
    assert len(calls) == 2
