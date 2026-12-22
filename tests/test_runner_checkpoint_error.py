"""Fehler am Review-Checkpoint halten den Lauf fortsetzbar an."""
# ruff: noqa: F811

import json
from types import SimpleNamespace

import pytest

from ki_dev.deltas import beads_changes
from ki_dev.deltas.command import run_command
from ki_dev.flow_ops.review import answers
from ki_dev.ops.git.finalizer import RepositoryFinalizer
from ki_dev.run_store import RunStore
from tests.test_runner_cli_package import invoke
from tests.test_runner_run_base_worktree import worktree  # noqa: F401


def test_invalid_bd_status_halts_and_resume_succeeds(
    tmp_path, worktree, monkeypatch,
):
    _, _, profile, _ = worktree
    fake = tmp_path / "bd"
    marker = tmp_path / "invalid-status"
    fake.write_text(
        "#!/bin/sh\n"
        f'if [ -f "{marker}" ]; then\n'
        "  echo invalid-json\n"
        "else\n"
        "  echo '{\"commit\": \"beads-base\"}'\n"
        "fi\n"
    )
    fake.chmod(0o755)
    existing = beads_changes.run_command

    def bd_command(argv):
        if argv[3:] == ["vc", "status", "--json"]:
            return run_command([str(fake), *argv[1:]])
        return existing(argv)

    monkeypatch.setattr(beads_changes, "run_command", bd_command)
    prepare = RepositoryFinalizer.prepare_review

    def fail_checkpoint(self, source):
        marker.touch()
        return prepare(self, source)

    monkeypatch.setattr(
        RepositoryFinalizer, "prepare_review", fail_checkpoint
    )
    result = invoke(
        tmp_path, "start", "x-1", "--profile", str(profile),
        "--run-id", "checkpoint",
    )
    assert result.exit_code == 0, result.output
    document = json.loads(result.stdout)
    assert document["status"] == "stopped"
    assert document["state"] == "implement.preflight"
    assert "bd vc status --json" in document["reason"]
    assert "kein JSON" in document["reason"]
    store = RunStore(tmp_path / "runs", "checkpoint")
    assert store.load_record()["status"] == "stopped"

    marker.unlink()
    monkeypatch.setattr(RepositoryFinalizer, "prepare_review", prepare)
    resumed = invoke(tmp_path, "resume", "checkpoint")
    assert resumed.exit_code == 0, resumed.output
    assert json.loads(resumed.stdout)["status"] == "finished"
    assert store.load_record()["status"] == "finished"


def test_unexpected_checkpoint_error_is_not_translated(monkeypatch):
    outcome = SimpleNamespace(report=None, event="checks_passed")
    monkeypatch.setattr(
        answers, "run_checks", lambda *_args, **_kwargs: outcome
    )

    class Finalizer:
        def prepare_review(self, _source):
            raise RuntimeError("unerwartet")

    call = SimpleNamespace(
        preflight=SimpleNamespace(extra={}, skip={}, parallel=1),
        command_runner=None, checks=None, position=None,
        finalizer=Finalizer(),
    )
    with pytest.raises(RuntimeError, match="unerwartet"):
        answers._checks(call, True, None)
