"""Start übernimmt Review-Arbeitsstand-Commits als Laufdelta: die
Git-Laufbasis ist ihr Vorfahre auf target_ref, Git bleibt
unverändert."""

import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from ki_dev.deltas import ChangeMedium, VcsRef, step_delta
from ki_dev.flow.model import load_flow
from ki_dev.ops.git import run_base
from ki_dev.ops.git.support import REVIEW_CHECKPOINT_MESSAGE
from ki_dev.run_store import RunStore
from ki_dev.runner import beads_base, cli
from tests.test_flow_map_start import _issue, _profile
from tests.test_flow_map_start import project as map_project
from tests.test_runner_cli_package import invoke, profile, writing_mock
from tests.test_runner_cli_package import project as project_fixture


def _git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True, capture_output=True, text=True,
    ).stdout.strip()


def _commit(repo, name, message):
    (repo / name).write_text(f"{name}\n")
    _git(repo, "add", name)
    _git(repo, "commit", "-q", "-m", message)


@pytest.fixture
def project(tmp_path, monkeypatch):
    """Projekt auf main; Arbeitszweig work; echte Laufbasis-Prüfung."""
    work = project_fixture.__wrapped__(tmp_path, monkeypatch)
    _git(work, "checkout", "-q", "-b", "work")
    monkeypatch.setattr(
        "ki_dev.runner.cli.finalization_base",
        run_base.finalization_base,
    )
    return work


def _start(tmp_path, project, path=None):
    return invoke(
        tmp_path, "start", "x-1", "--profile",
        str(path or profile(tmp_path, project)), "--run-id", "basis",
    )


def _saved_base(tmp_path):
    return RunStore(tmp_path / "runs", "basis").load_record()["data"]


def test_one_checkpoint_saves_its_parent(
    tmp_path, project, monkeypatch
):
    writing_mock(monkeypatch)
    base = _git(project, "rev-parse", "HEAD")
    _commit(project, "a.txt", REVIEW_CHECKPOINT_MESSAGE)
    result = _start(tmp_path, project)
    assert result.exit_code == 0, result.output
    assert _saved_base(tmp_path)["run_base"] == base


def test_stacked_checkpoints_save_ancestor_on_target(
    tmp_path, project, monkeypatch
):
    writing_mock(monkeypatch)
    base = _git(project, "rev-parse", "HEAD")
    _commit(project, "a.txt", REVIEW_CHECKPOINT_MESSAGE)
    _commit(project, "b.txt", REVIEW_CHECKPOINT_MESSAGE)
    result = _start(tmp_path, project)
    assert result.exit_code == 0, result.output
    assert _saved_base(tmp_path)["run_base"] == base


@pytest.mark.parametrize("advanced", [False, True])
def test_head_on_target_is_saved_as_before(
    tmp_path, project, monkeypatch, advanced
):
    writing_mock(monkeypatch)
    head = _git(project, "rev-parse", "HEAD")
    if advanced:
        _git(project, "branch", "-f", "main", _commit_on_main(project))
    result = _start(tmp_path, project)
    assert result.exit_code == 0, result.output
    assert _saved_base(tmp_path)["run_base"] == head


def _commit_on_main(project):
    """Commit auf main, ohne den Arbeitszweig zu bewegen."""
    tree = _git(project, "rev-parse", "HEAD^{tree}")
    return _git(
        project, "commit-tree", tree, "-p", "main", "-m", "Ziel weiter"
    )


def test_beads_store_replaces_only_git_part(
    tmp_path, project, monkeypatch
):
    writing_mock(monkeypatch)
    beads = VcsRef(ChangeMedium.BEADS, "beads-1")
    monkeypatch.setattr(cli, "beads_store_exists", lambda _: True)
    for module in (step_delta, beads_base):
        monkeypatch.setattr(
            module, "capture_beads_ref", lambda _: beads
        )
    base = _git(project, "rev-parse", "HEAD")
    _commit(project, "a.txt", REVIEW_CHECKPOINT_MESSAGE)
    result = _start(tmp_path, project)
    assert result.exit_code == 0, result.output
    data = _saved_base(tmp_path)
    assert data["run_base"]["git"] == {"medium": "git", "value": base}
    expected = {"medium": "beads", "value": "beads-1"}
    assert data["run_base"]["beads"] == expected
    assert data["beads_base"] == expected


def test_flow_without_freeze_keeps_head(tmp_path, monkeypatch):
    work = map_project.__wrapped__(tmp_path, monkeypatch)
    monkeypatch.setattr(
        cli, "read_issue", lambda *_: _issue(["notizen.md:1"])
    )
    monkeypatch.setattr(
        "ki_dev.runner.cli.finalization_base",
        run_base.finalization_base,
    )
    _git(work, "checkout", "-q", "-b", "work")
    _commit(work, "a.txt", REVIEW_CHECKPOINT_MESSAGE)
    head = _git(work, "rev-parse", "HEAD")
    path = _profile(tmp_path, work)
    path.write_text(path.read_text().replace(
        'target_ref = "HEAD"', 'target_ref = "refs/heads/main"'
    ))
    flow = load_flow("map")
    assert "git.freeze" not in {b.do for b in flow.bindings.values()}
    result = CliRunner().invoke(
        cli.commands(flow, tmp_path / "flow.toml"),
        ["start", "x-1", "--profile", str(path), "--run-id", "basis",
         "--runs-dir", str(tmp_path / "runs")],
    )
    assert result.exit_code == 0, result.output
    assert _saved_base(tmp_path)["run_base"] == head


def _git_state(project):
    return (
        _git(project, "rev-parse", "HEAD"),
        _git(
            project, "status", "--porcelain=v1",
            "--untracked-files=all",
        ),
    )


@pytest.mark.parametrize("between", [False, True])
def test_foreign_commit_stops_before_agent_call(
    tmp_path, project, monkeypatch, between
):
    calls = writing_mock(monkeypatch)
    if between:
        _commit(project, "a.txt", REVIEW_CHECKPOINT_MESSAGE)
    _commit(project, "f.txt", "Liegengebliebener Commit")
    foreign = _git(project, "rev-parse", "--short", "HEAD")
    if between:
        _commit(project, "b.txt", REVIEW_CHECKPOINT_MESSAGE)
    before = _git_state(project)
    result = _start(tmp_path, project)
    assert result.exit_code == 2
    assert foreign in result.output
    assert "Liegengebliebener Commit" in result.output
    assert calls == []
    assert _git_state(project) == before


def test_unresolvable_target_stops_without_git_output(
    tmp_path, project, monkeypatch
):
    calls = writing_mock(monkeypatch)
    _commit(project, "a.txt", REVIEW_CHECKPOINT_MESSAGE)
    path = profile(tmp_path, project)
    path.write_text(path.read_text().replace(
        'target_ref = "refs/heads/main"',
        'target_ref = "refs/heads/fehlt"',
    ))
    result = _start(tmp_path, project, path)
    assert result.exit_code == 2
    assert (
        "Zielreferenz refs/heads/fehlt nicht auflösbar" in result.output
    )
    assert "fatal" not in result.output
    assert calls == []


def test_without_real_setup_base_check_returns_head():
    assert cli.finalization_base(
        Path("fehlt"), "refs/heads/fehlt", "abc"
    ) == "abc"


@pytest.mark.real_setup
def test_real_setup_binds_real_base_check():
    assert cli.finalization_base is run_base.finalization_base
