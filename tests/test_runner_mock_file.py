"""Mock-Wirkung und geregelter Halt im Paketlauf."""

import json
import subprocess

from ki_dev.deltas import ChangeMedium, VcsRef, step_delta
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.git import finalizer
from ki_dev.runner import cli
from tests.guideline_fixtures import write_guidelines
from tests.step_cli_fixtures import _command, _preflight_project
from tests.test_runner_cli_package import invoke, profile
from tests.test_runner_cli_package import project as project


def test_mock_file_finishes(tmp_path, project):
    path = profile(tmp_path, project)
    path.write_text(path.read_text().replace(
        '[worker]\nexecutor = "mock"',
        '[worker]\nexecutor = "mock"\nfile = "MOCK.md"',
    ))
    result = invoke(
        tmp_path, "start", "x-1", "--profile", str(path),
        "--run-id", "mock-file",
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == "finished"
    assert "Runde " in (project / "MOCK.md").read_text()


def test_exhausted_mock_stops_without_traceback(tmp_path, project):
    path = profile(tmp_path, project)
    path.write_text(path.read_text().replace(
        "answers = ['{}', '{}']", "answers = []"
    ))
    result = invoke(
        tmp_path, "start", "x-1", "--profile", str(path),
        "--run-id", "exhausted",
    )
    assert result.exit_code == 0, result.output
    document = json.loads(result.stdout)
    assert document["status"] == "paused_interactive"
    assert "mock: keine Antwort mehr vorgegeben" in document["reason"]
    assert "Lauf exhausted, 0 Antworten" in document["reason"]
    assert "Traceback" not in result.stderr


def test_mock_file_integrates_reviewed_tree(tmp_path, monkeypatch):
    git_config = tmp_path / "gitconfig"
    git_config.write_text("[init]\n\tdefaultBranch = main\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(git_config))
    target = tmp_path / "target"
    source = tmp_path / "source"
    target.mkdir()
    _preflight_project(
        target, checks=f'[{_command("ok", "print(1)")}]'
    )
    write_guidelines(target)

    def git(*args):
        return subprocess.run(
            ["git", "-C", str(target), *args], check=True,
            capture_output=True, text=True,
        ).stdout.strip()

    git("checkout", "-B", "main")
    git("add", "-A")
    git("commit", "-m", "project")
    git("worktree", "add", "-b", "worker", str(source))
    (source / ".beads").mkdir()
    exclude = target / ".git" / "info" / "exclude"
    exclude.write_text(".beads/\n")
    def beads_ref(_):
        return VcsRef(ChangeMedium.BEADS, "base")
    monkeypatch.setattr(cli, "beads_store_exists", lambda _: True)
    monkeypatch.setattr(step_delta, "capture_beads_ref", beads_ref)
    monkeypatch.setattr(finalizer, "capture_beads_ref", beads_ref)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        cli, "read_issue", lambda *_: BeadInput(
            id="x-1", title="Auftrag", description="Beschreibung",
            design="Design",
            acceptance_criteria="1. Ergebnis\n2. [error] Fehlerfall",
        ),
    )
    path = profile(tmp_path, source)
    path.write_text(path.read_text().replace(
        "answers = ['{}', '{}']", "answers = ['{}']\nfile = 'MOCK.md'"
    ).replace(
        f'target_workdir = {json.dumps(str(source))}',
        f'target_workdir = {json.dumps(str(target))}',
    ))
    result = invoke(
        tmp_path, "start", "x-1", "--profile", str(path),
        "--run-id", "real-finalizer",
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == "finished"
    assert "Runde " in (target / "MOCK.md").read_text()
    assert git("status", "--porcelain") == ""
