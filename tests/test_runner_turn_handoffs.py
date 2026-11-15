"""Originaltexte je Operation vor dem Executor-Aufruf sichern."""

import json
from dataclasses import replace

import pytest

from ki_dev.adapter.executors import Effort
from ki_dev.adapter.mock import MockAnswers
from ki_dev.flow.model import load_flow
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner import cli
from ki_dev.runner.safety import CallLedger
from tests.agent_session_factory import agent_session
from tests.executor_specs import LOCAL
from tests.test_runner_cli_package import invoke, profile
from tests.test_runner_cli_package import project as project
from tests.test_runner_dispatch import Inbox, _answer, _runner
from tests.test_runner_dispatch_budget import Booked, _booked_runner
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


def test_resume_reuses_identical_text(tmp_path):
    inbox = Inbox()
    run = _runner(tmp_path, {"worker": inbox})
    assert run.start({})["status"] == "awaiting_input"
    path, = (run.store.run_dir / "handoffs/turns").glob("*.md")
    before = path.stat()
    assert run.resume()["status"] == "awaiting_input"
    assert list(path.parent.glob("*.md")) == [path]
    assert path.stat().st_mtime_ns == before.st_mtime_ns
    assert inbox.prompts == [path.read_text(encoding="utf-8")] * 2


def test_resume_preserves_changed_text(tmp_path):
    inbox = Inbox()
    run = _runner(tmp_path, {"worker": inbox})
    assert run.start({})["status"] == "awaiting_input"
    original = inbox.prompts[0]
    changed = "Geändert: äöü\r\n\n"
    run.turns = replace(run.turns, render=lambda _: changed)
    run.effects.turns = run.turns
    for _ in range(2):
        assert run.resume()["status"] == "awaiting_input"
    paths = sorted((run.store.run_dir / "handoffs/turns").glob("*.md"))
    assert {p.name: p.read_bytes() for p in paths} == {
        "op-00000001-worker.md": original.encode("utf-8"),
        "op-00000001-worker-2.md": changed.encode("utf-8"),
    }
    assert inbox.prompts == [original, changed, changed]


@pytest.mark.parametrize(
    "failure", ["permission", "directory", "encoding"]
)
@pytest.mark.parametrize("call_limit", [1, 6])
def test_storage_error_halts_before_executor(
    tmp_path, monkeypatch, failure, call_limit
):
    worker = Booked(["done"])
    review = MockAnswers(LOCAL, [_answer("PASS")])
    executors = {"worker": worker, "review": review}
    run = _booked_runner(tmp_path, executors)
    if failure == "permission":
        write = RunStore._write_bytes_once

        def deny(self, path, encoded):
            if path.suffix == ".md":
                raise PermissionError("Übergabetext nicht schreibbar")
            return write(self, path, encoded)

        monkeypatch.setattr(RunStore, "_write_bytes_once", deny)
        expected = "PermissionError: Übergabetext nicht schreibbar"
    elif failure == "directory":
        directory = run.store.run_dir / "handoffs/turns"
        directory.parent.mkdir(parents=True)
        directory.write_text("Keine Ablage")
        expected = "FileExistsError:"
    else:
        run.turns = replace(run.turns, render=lambda _: "\ud800")
        run.effects.turns = run.turns
        expected = "UnicodeEncodeError:"
    halt = run.start(
        {}, limits={"run": {"max_agent_calls": call_limit}}
    )
    assert halt["status"] == "stopped"
    assert expected in halt["reason"]
    assert worker.prompts == []
    ledger = CallLedger(run.store)
    assert ledger.totals() == {
        "calls": 0, "tokens": 0, "cost_usd": 0.0, "gaps": [],
    }
    result_path, = (run.store.run_dir / "calls").glob(
        "*-result.json"
    )
    result = json.loads(result_path.read_text())
    assert result["started"] is False
    assert result["error"] == "Ablage gescheitert, kein Aufruf"

    if failure == "permission":
        monkeypatch.setattr(RunStore, "_write_bytes_once", write)
    elif failure == "directory":
        directory.unlink()
    resumed = _booked_runner(tmp_path, executors).resume()
    assert resumed["status"] == "finished", resumed.get("reason")
    assert len(worker.prompts) == 1
    assert ledger.totals() == {
        "calls": 1, "tokens": 30, "cost_usd": 0.0, "gaps": [],
    }


def test_changed_texts_remain_immutable(tmp_path):
    store = RunStore(tmp_path, "versions")
    for text in ("eins", "zwei", "drei", "zwei", "eins"):
        store.write_turn_handoff("op-1", "author", text)
    paths = sorted((store.run_dir / "handoffs/turns").glob("*.md"))
    assert {p.name: p.read_text() for p in paths} == {
        "op-1-author.md": "eins",
        "op-1-author-2.md": "zwei",
        "op-1-author-3.md": "drei",
    }


def test_handoff_without_role(tmp_path):
    store = RunStore(tmp_path, "no-role")
    store.write_turn_handoff("op-1", None, "Entscheidung\n")
    path = store.run_dir / "handoffs/turns/op-1-none.md"
    assert path.read_bytes() == b"Entscheidung\n"


@pytest.mark.parametrize("field", ["operation_id", "role"])
@pytest.mark.parametrize("value", ["", ".", "..", "../outside"])
def test_invalid_path_component_is_rejected(tmp_path, field, value):
    store = RunStore(tmp_path, "invalid")
    args = {"operation_id": "op-1", "role": "author", field: value}
    with pytest.raises(RunStoreError, match="Übergabebezug"):
        store.write_turn_handoff(**args, text="Text")
    assert not store.run_dir.exists()
