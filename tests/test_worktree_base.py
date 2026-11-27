"""Arbeitsbaum-Basis vor dem Start eines Agentenaufrufs."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from ki_dev.adapter.mock import MockAnswers
from ki_dev.deltas import DeltaCommandError, capture_worktree_ref
from ki_dev.flow_ops.review.model import FinalizationModel
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner.bound import BoundOperations
from ki_dev.runner.dispatch import Dispatch
from ki_dev.runner.handoff import Handoff
from ki_dev.runner.package import PackageRunner
from ki_dev.runner.worktree_base import MEDIUM, WorktreeBase
from tests.executor_specs import LOCAL
from tests.finalize_helpers import finalization_catalog
from tests.test_runner_dispatch import (
    FLOW,
    Inbox,
    _answer,
    _catalog,
    _read,
)


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    work = tmp_path / "arbeit"
    work.mkdir()
    _git(work, "init", "-q")
    _git(work, "config", "user.email", "ki-dev-test@example.invalid")
    _git(work, "config", "user.name", "ki-dev test")
    (work / "README.md").write_text("# Testfeld\n", encoding="utf-8")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "Start")
    return work


def _store(tmp_path: Path) -> RunStore:
    return RunStore(tmp_path / "runs", "b")


def _bases(store: RunStore) -> dict[str, object]:
    folder = store.run_dir / f"{MEDIUM}-turns"
    return {
        path.stem: store.load_turn_base(MEDIUM, path.stem)
        for path in sorted(folder.glob("*.json"))
    }


def _runner(tmp_path: Path, workdir: Path, worker, review=None):
    store = _store(tmp_path)
    executors = {"worker": worker, "review": review or Inbox()}
    turns = Dispatch(
        FLOW, executors,
        render=lambda h: f"Übergabe {h.state} {h.attempt}",
        read=_read, workdir=workdir, store=store,
        worktree_base=WorktreeBase(workdir, store),
    )
    return PackageRunner(
        FLOW,
        BoundOperations(FLOW.bindings, {
            **finalization_catalog(), **_catalog(),
        }),
        store, model=FinalizationModel, turns=turns,
    )


class Witness(Inbox):
    """Bote, der beim Aufruf die schon gespeicherten Basen festhält."""

    def __init__(self, store: RunStore):
        super().__init__()
        self.store = store
        self.seen: list[dict[str, object]] = []

    def ask(self, request):
        self.seen.append(_bases(self.store))
        return super().ask(request)


def test_base_is_stored_before_the_role_turn_starts(tmp_path, repo):
    witness = Witness(_store(tmp_path))
    run = _runner(tmp_path, repo, witness)
    halt = run.start({})
    assert (halt["status"], halt["state"]) == (
        "awaiting_input", "implement")
    assert witness.seen == [{
        "op-00000001": capture_worktree_ref(repo),
    }]


def test_repeated_operation_keeps_its_base(tmp_path, repo):
    store = _store(tmp_path)
    witness = Witness(store)
    run = _runner(tmp_path, repo, witness)
    run.start({})
    first = _bases(store)
    (repo / "neu.py").write_text("print(1)\n", encoding="utf-8")
    halt = run.resume()
    assert halt["status"] == "awaiting_input"
    assert len(witness.seen) == 2
    assert _bases(store) == first
    assert first["op-00000001"] != capture_worktree_ref(repo)


def test_turn_started_twice_keeps_first_value(tmp_path, repo):
    store = _store(tmp_path)
    base = WorktreeBase(repo, store)
    handoff = Handoff("implement", "b:1", {}, operation="op-1")
    base.turn_started(handoff)
    first = base.load("op-1")
    (repo / "neu.py").write_text("print(1)\n", encoding="utf-8")
    base.turn_started(handoff)
    assert base.load("op-1") == first


def test_only_role_turns_store_a_base(tmp_path, repo):
    worker = MockAnswers(LOCAL, [_answer("done")])
    review = MockAnswers(LOCAL, [_answer("PASS")])
    run = _runner(tmp_path, repo, worker, review)
    assert run.start({})["state"] == "finished"
    # Zwei Übergaben mit Rolle; Vorlauf und Finalisierung sind
    # gebundene Operationen ohne Rolle.
    assert len(_bases(_store(tmp_path))) == 2


def test_turn_without_role_stores_no_base(tmp_path, repo):
    store = _store(tmp_path)
    turns = Dispatch(
        FLOW, {}, render=str, read=_read,
        workdir=repo, store=store,
        worktree_base=WorktreeBase(repo, store),
    )
    turns.turn_starting(
        Handoff("implement.decision", "b:1", {}, operation="op-1")
    )
    assert _bases(store) == {}


def test_capture_failure_stops_run_failed(tmp_path):
    plain = tmp_path / "kein-repo"
    plain.mkdir()
    store = _store(tmp_path)
    witness = Witness(store)
    halt = _runner(tmp_path, plain, witness).start({})
    assert (halt["status"], halt["state"]) == ("stopped", "implement")
    assert halt["reason"].startswith(
        "RunStoreError: Arbeitsbaum-Stand nicht erfassbar: implement")
    assert witness.seen == []
    assert _bases(store) == {}
    events = [event.get("event") for event in store.load_events()]
    assert "start" not in events


def test_capture_failure_keeps_delta_command_error(tmp_path):
    plain = tmp_path / "kein-repo"
    plain.mkdir()
    base = WorktreeBase(plain, _store(tmp_path))
    handoff = Handoff("implement", "b:1", {}, operation="op-1")
    with pytest.raises(RunStoreError) as info:
        base.turn_started(handoff)
    assert isinstance(info.value.__cause__, DeltaCommandError)
