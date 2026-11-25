"""Laufbasis im Worktree und geregelte Finalisierungsfehler."""

import json
import subprocess
from pathlib import Path

import pytest

from ki_dev.deltas import beads_changes
from ki_dev.deltas.command import CommandOutput, DeltaCommandError
from ki_dev.ops.checks.empty import resolve_run_base
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.git.finalizer import RepositoryFinalizer
from ki_dev.ops.git.support import FinalizationFailure
from ki_dev.run_store import RunStore
from ki_dev.runner import cli
from tests.guideline_fixtures import write_guidelines
from tests.handoff_fixtures import _command, _preflight_project
from tests.test_runner_cli_package import invoke, profile, writing_mock
from tests.test_runner_cli_package import project as project


def git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True,
        capture_output=True, text=True,
    ).stdout.strip()


@pytest.fixture
def worktree(tmp_path, monkeypatch):
    target = tmp_path / "ziel"
    # Der Bau liegt im Baum eines fremden Beads-Projekts.
    foreign = tmp_path / "fremd"
    source = foreign / "arbeit"
    target.mkdir()
    (foreign / ".beads").mkdir(parents=True)
    (foreign / ".beads" / "test-ref").write_text("fremd-base")
    _preflight_project(
        target, checks=f'[{_command("ok", "print(1)")}]'
    )
    write_guidelines(target)
    git(target, "checkout", "-B", "main")
    git(target, "add", "-A")
    git(target, "commit", "-m", "Projekt")
    git(target, "worktree", "add", "-b", "worker", str(source))
    (target / ".git" / "info" / "exclude").write_text(".beads/\n")
    (target / ".beads").mkdir()
    # Nur lesende bd-Ausgaben simulieren; kein echter Beads-Zugriff.
    # Der Speicher liegt ausschließlich im Haupt-Worktree.
    (target / ".beads" / "test-ref").write_text("beads-base")
    calls = []

    def bd_command(argv):
        assert argv[:2] == ["bd", "-C"]
        calls.append(argv)
        # Wie bd: das erste .beads aufwärts ab dem -C-Ordner.
        start = Path(argv[2])
        store = next(
            folder / ".beads" for folder in (start, *start.parents)
            if (folder / ".beads").is_dir()
        )
        ref = (store / "test-ref").read_text()
        if argv[3:] == ["where", "--json"]:
            payload = {"path": str(store)}
        elif argv[3:5] == ["vc", "status"]:
            payload = {"commit": ref}
        else:
            assert argv[3] == "diff"
            if argv[-1] != "--json":
                return CommandOutput(
                    tuple(argv), 0, f"Bead x-1 geändert ({ref})", "",
                )
            payload = [{"IssueID": "x-1", "DiffType": "modified"}]
        return CommandOutput(tuple(argv), 0, json.dumps(payload), "")

    monkeypatch.setattr(beads_changes, "run_command", bd_command)
    monkeypatch.setattr(
        cli, "read_issue", lambda *_: BeadInput(
            id="x-1", title="Auftrag", description="Beschreibung",
            design="Design",
            acceptance_criteria="1. Ergebnis\n2. [error] Fehlerfall",
        ),
    )
    monkeypatch.chdir(tmp_path)
    path = profile(tmp_path, source)
    path.write_text(path.read_text().replace(
        "answers = ['{}', '{}']", "answers = ['{}']\nfile = 'MOCK.md'"
    ).replace(
        f'target_workdir = {json.dumps(str(source))}',
        f'target_workdir = {json.dumps(str(target))}',
    ))
    assert not (source / ".beads").exists()
    return source, target, path, calls


def test_worktree_run_base_finishes(tmp_path, worktree):
    source, target, path, calls = worktree
    base = git(target, "rev-parse", "HEAD")
    result = invoke(
        tmp_path, "start", "x-1", "--profile", str(path),
        "--run-id", "worktree",
    )
    assert result.exit_code == 0, result.output
    document = json.loads(result.stdout)
    assert document["status"] == "finished"
    assert document["state"] == "finished"
    data = RunStore(tmp_path / "runs", "worktree").load_record()["data"]
    assert data["run_base"]["git"]["value"] == base
    assert data["run_base"]["beads"]["value"] == "beads-base"
    assert data["reviewed_refs"]["beads"] == data["run_base"]["beads"]
    assert len(calls) >= 2
    # Laufbasis, Schrittdelta und Finalisierung: derselbe Beads-Ort.
    assert {argv[2] for argv in calls} == {str(target)}
    final = data["final"]["final_commit"]
    assert git(target, "rev-parse", "HEAD") == final
    assert git(target, "rev-parse", "HEAD^") == base
    assert git(target, "rev-parse", "HEAD^{tree}") == git(
        source, "rev-parse", "HEAD^{tree}"
    )
    assert "Runde " in (target / "MOCK.md").read_text()
    assert git(target, "status", "--porcelain") == ""


@pytest.mark.parametrize(
    "legacy", [True, False], ids=["str", "no-beads"],
)
def test_invalid_run_base_halts_as_json(
    tmp_path, worktree, monkeypatch, legacy
):
    _, target, path, _ = worktree
    base = git(target, "rev-parse", "HEAD")
    freeze = RepositoryFinalizer.freeze

    def invalid_base(self, **kwargs):
        refs = kwargs["base_refs"]
        kwargs["base_refs"] = refs["git"]["value"] if legacy else {
            "git": refs["git"],
        }
        return freeze(self, **kwargs)

    monkeypatch.setattr(RepositoryFinalizer, "freeze", invalid_base)
    result = invoke(
        tmp_path, "start", "x-1", "--profile", str(path),
        "--run-id", "invalid",
    )
    assert result.exit_code == 0, result.output
    document = json.loads(result.stdout)
    assert document["state"] == "error"
    assert document["status"] == "finished"
    medium = "git" if legacy else "beads"
    assert document["reason"] == (
        f"FinalizationFailure: {medium}-Referenz fehlt"
    )
    assert "Traceback" not in result.output + result.stderr
    assert git(target, "rev-parse", "HEAD") == base
    store = RunStore(tmp_path / "runs", "invalid")
    assert store.load_record()["pending"] is None
    assert store.load_record()["data"].get("integration") is None
    status = invoke(tmp_path, "status", "invalid")
    assert status.exit_code == 0, status.output
    assert json.loads(status.stdout)["reason"] == document["reason"]


def test_non_object_refs_raise_finalization_failure(tmp_path):
    finalizer = RepositoryFinalizer(
        tmp_path, "refs/heads/main", "Fertig",
    )
    with pytest.raises(FinalizationFailure, match="git-Referenz fehlt"):
        finalizer.freeze(
            source=tmp_path, run_id="invalid", base_refs="old-hash",
            reviewed_refs={},
        )


@pytest.mark.parametrize("operation", ["where", "vc"])
def test_existing_store_errors_remain_errors(
    tmp_path, worktree, monkeypatch, operation,
):
    source, _, path, _ = worktree
    original = beads_changes.run_command

    def failing(argv):
        if argv[3] == operation:
            return CommandOutput(
                tuple(argv), 1, "", "Zugriff verweigert",
            )
        return original(argv)

    monkeypatch.setattr(beads_changes, "run_command", failing)
    result = invoke(
        tmp_path, "start", "x-1", "--profile", str(path),
        "--run-id", "broken-store",
    )
    assert result.exit_code == 2, result.output
    assert "Zugriff verweigert" in result.output
    assert "Traceback" not in result.output + result.stderr
    store = RunStore(tmp_path / "runs", "broken-store")
    assert not store.record_path.exists()
    assert not (source / "MOCK.md").exists()


def test_preflight_run_base_uses_own_store(worktree):
    source, target, _, calls = worktree
    base = resolve_run_base(source, None)
    assert base == {
        "git": git(source, "rev-parse", "HEAD"), "beads": "beads-base",
    }
    assert {argv[2] for argv in calls} == {str(target)}


def test_package_beads_change_requires_accept(tmp_path, worktree):
    _, target, path, calls = worktree
    path.write_text(path.read_text().replace(
        "max_agent_calls = 6", "max_agent_calls = 1",
    ))
    result = invoke(
        tmp_path, "start", "x-1", "--profile", str(path),
        "--run-id", "fremder-baum",
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == "stopped"
    store = RunStore(tmp_path / "runs", "fremder-baum")
    run_base = store.load_record()["data"]["run_base"]
    assert run_base["beads"]["value"] == "beads-base"
    (target / ".beads" / "test-ref").write_text("beads-neu")
    path.write_text(path.read_text().replace(
        "max_agent_calls = 1", "max_agent_calls = 6",
    ))
    result = invoke(
        tmp_path, "resume", "fremder-baum", "--profile", str(path),
    )
    assert result.exit_code == 2, result.output
    assert "--accept-beads beads-neu" in result.output
    assert {argv[2] for argv in calls} == {str(target)}


@pytest.mark.parametrize("raw", ["not-json", "{}", '{"path": ""}'])
def test_store_discovery_requires_valid_response(
    tmp_path, monkeypatch, raw,
):
    git(tmp_path, "init", "-q")
    (tmp_path / ".beads").mkdir()
    monkeypatch.setattr(
        beads_changes, "run_command",
        lambda argv: CommandOutput(tuple(argv), 0, raw, ""),
    )
    with pytest.raises(DeltaCommandError):
        beads_changes.beads_store_exists(tmp_path)


def test_no_store_keeps_git_base_and_resumes(
    tmp_path, project, monkeypatch,
):
    writing_mock(monkeypatch, metered=True)
    path = profile(tmp_path, project, bound=1)
    base = git(project, "rev-parse", "HEAD")
    result = invoke(
        tmp_path, "start", "x-1", "--profile", str(path),
        "--run-id", "without-beads",
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == "stopped"
    store = RunStore(tmp_path / "runs", "without-beads")
    assert store.load_record()["data"]["run_base"] == base
    path.write_text(path.read_text().replace(
        "max_agent_calls = 1", "max_agent_calls = 6",
    ))
    result = invoke(
        tmp_path, "resume", "without-beads", "--profile", str(path),
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == "finished"
    assert store.load_record()["data"]["run_base"] == base
