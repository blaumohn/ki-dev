"""Profil-Container: Executor und Vorlauf ohne Docker prüfen."""

import json
from dataclasses import replace

import pytest

from ki_dev.adapter.executors import ContainerProcess, TurnRequest
from ki_dev.adapter.executors import container as container_module
from ki_dev.ops.checks import preflight
from ki_dev.ops.checks.preflight_config import CommandResult
from ki_dev.run_store import RunStore
from ki_dev.runner import cli
from ki_dev.runner.container import container_process
from ki_dev.runner.profile import executors
from tests.test_container_process import _result
from tests.test_runner_cli_package import (
    invoke,
    profile,
    writing_mock,
)
from tests.test_runner_cli_package import (
    project as project,
)
from tests.test_runner_profile import profile as load_test_profile


@pytest.fixture
def launcher(tmp_path):
    path = tmp_path / "agent-container"
    path.touch()
    return path


def _container(path, launcher):
    with path.open("a") as stream:
        stream.write(
            '\n[container]\nlauncher = '
            + json.dumps(str(launcher)) + '\n'
        )


@pytest.mark.parametrize("container", [False, True])
def test_executor_uses_profile_process(
    tmp_path, launcher, monkeypatch, container
):
    seen = []

    def process(argv, **kwargs):
        seen.append((argv, kwargs))
        return _result(stdout="Antwort")

    monkeypatch.setattr(container_module, "run_cli_turn", process)
    loaded = load_test_profile(tmp_path)
    loaded = replace(
        loaded,
        roles={"worker": loaded.roles["review"]},
        container={"launcher": str(launcher)} if container else None,
    )
    actor = executors(
        loaded, RunStore(tmp_path / "runs", "r"), process=process,
    )["worker"]
    actor.executor.send_turn(TurnRequest(
        session_id="12345678-1234-1234-1234-123456789abc",
        message="Auftrag", model="model", effort=actor.effort,
        workdir=tmp_path, env={},
    ))
    argv, kwargs = seen[-1]
    if container:
        assert argv[:3] == [str(launcher), "--workdir", str(tmp_path)]
        assert argv[argv.index("run") + 1:][:2] == ["codex", "exec"]
    else:
        assert argv[:2] == ["codex", "exec"]
        assert kwargs["cwd"] == tmp_path


@pytest.mark.parametrize("container", [False, True])
def test_profile_checks_use_same_launcher(
    tmp_path, project, launcher, monkeypatch, container
):
    writing_mock(monkeypatch)
    path = profile(tmp_path, project)
    if container:
        _container(path, launcher)
        (project / ".beads").mkdir()
    seen = []
    local = []

    def process(argv, **kwargs):
        seen.append((argv, kwargs))
        return _result(stdout="container bestanden")

    def host(root, spec):
        local.append((root, spec))
        return CommandResult(
            spec.name, spec.argv, "pass", 0, "host bestanden", False,
        )

    monkeypatch.setattr(container_module, "run_cli_turn", process)
    monkeypatch.setattr(preflight, "_run_command", host)
    result = invoke(tmp_path, "start", "x-1", "--profile", str(path),
                    "--run-id", "checks")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == "finished"
    if container:
        assert local == []
        argv, kwargs = seen[-1]
        assert argv[:3] == [str(launcher), "--workdir", str(project)]
        assert argv[argv.index("run") + 2:] == ["-c", "print(2)"]
        assert 0 < kwargs["timeout_s"] <= 360
        assert len(seen) == 2
    else:
        assert seen == []
        assert local[0][0] == project
        assert local[0][1].name == "profile-unit"
    artifact, = (project / preflight.ARTIFACT_DIR).glob("*.json")
    report = json.loads(artifact.read_text())
    expected = "container bestanden" if container else "host bestanden"
    assert report["commands"][0]["detail"] == expected
    assert report["valid"] is True


def test_missing_launcher_fails_before_any_call(
    tmp_path, project, monkeypatch
):
    path = profile(tmp_path, project)
    _container(path, tmp_path / "fehlt")

    def forbidden(*args, **kwargs):
        pytest.fail("Fehlender Launcher darf keinen Aufruf starten")

    monkeypatch.setattr(cli, "read_issue", forbidden)
    monkeypatch.setattr(cli, "_finalizer", forbidden)
    monkeypatch.setattr(cli, "executors", forbidden)
    monkeypatch.setattr(container_module, "run_cli_turn", forbidden)
    result = invoke(tmp_path, "start", "x-1", "--profile", str(path))
    assert result.exit_code == 2, result.output
    assert "container.launcher:" in result.output
    assert "make setup-runtime" in result.output
    assert not (tmp_path / "runs").exists()


def test_default_and_expanded_launcher(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    launcher = (
        tmp_path / "ki-dev/agent-container/scripts/agent-container"
    )
    launcher.parent.mkdir(parents=True)
    launcher.touch()
    assert container_process({}) == ContainerProcess(launcher)
    monkeypatch.setenv("HOME", str(tmp_path))
    assert container_process({
        "launcher": "~/ki-dev/agent-container/scripts/agent-container",
    }) == ContainerProcess(launcher)
    assert container_process(None) is None
