"""Übergabetexte des Umsetzungsablaufs im Runner."""

import json

from ki_dev.adapter.executors import Effort
from ki_dev.flow.model import load_flow
from ki_dev.run_store import RunStore
from ki_dev.runner import cli
from tests.agent_session_factory import agent_session
from tests.executor_specs import LOCAL
from tests.test_runner_cli_package import invoke, profile
from tests.test_runner_cli_package import project as project
from tests.test_runner_output_schema import RecordingExecutor


def test_run_saves_exact_turn_requests(tmp_path, project, monkeypatch):
    flow = load_flow("implement")
    executor = RecordingExecutor(flow)
    agent = agent_session(
        executor, None, "model", Effort.LOW, spec=LOCAL
    )
    monkeypatch.setattr(
        cli, "executors",
        lambda *_a, **_k: {"worker": agent, "review": agent},
    )
    result = invoke(
        tmp_path, "start", "x-1", "--profile",
        str(profile(tmp_path, project)), "--run-id", "texts",
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == "finished"
    store = RunStore(tmp_path / "runs", "texts")
    directory = store.run_dir / "handoffs/turns"
    paths = sorted(directory.glob("*.md"))
    operations = [
        op for op in store.artifact_ids()
        if (store.load_artifact(op)["result"].get("adapter")
            == LOCAL.name)
    ]
    assert len(operations) == len(executor.requests) == 2
    assert [p.name for p in paths] == [
        f"{op}-{role}.md"
        for op, role in zip(
            operations, ("worker", "review"), strict=True
        )
    ]
    assert [p.read_bytes() for p in paths] == [
        r.message.encode("utf-8") for r in executor.requests
    ]
    worker_text = executor.requests[0].message
    assert "Schritt: implement\n" in worker_text
    assert "Rolle: Umsetzer." in worker_text
    assert '"event": "blocked"' in worker_text


