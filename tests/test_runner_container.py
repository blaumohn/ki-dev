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
from ki_dev.runner import container as runner_container
from ki_dev.runner.container import agent_image, container_process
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
from tests.test_runner_cli_resume import start, store
from tests.test_runner_profile import profile as load_test_profile

pytestmark = pytest.mark.usefixtures("image_present")

VARIABLE = "KI_DEV_AGENT_IMAGE"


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
def test_executor_uses_given_process(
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
    given = (
        container_process(loaded.container, "x:1") if container
        else process
    )
    actor = executors(
        loaded, RunStore(tmp_path / "runs", "r"), process=given,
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
        assert kwargs["env"]["KI_DEV_AGENT_IMAGE"] == "x:1"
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
    monkeypatch.setattr("sys.prefix", str(tmp_path / "plain/venv"))
    relative = "agent-container/scripts/agent-container"
    launcher = tmp_path / "ki-dev/versions/v1" / relative
    launcher.parent.mkdir(parents=True)
    launcher.touch()
    (tmp_path / "ki-dev/current").symlink_to("versions/v1")
    assert container_process({}, "x:1") == ContainerProcess(
        launcher.resolve(), "x:1"
    )
    monkeypatch.setenv("HOME", str(tmp_path))
    assert container_process({
        "launcher": f"~/ki-dev/versions/v1/{relative}",
    }, "x:1") == ContainerProcess(launcher, "x:1")
    assert container_process(None, None) is None


@pytest.mark.parametrize(("values", "environ", "expected"), [
    ({"image": "x:1"}, {"KI_DEV_AGENT_IMAGE": "var:1"}, "x:1"),
    ({}, {"KI_DEV_AGENT_IMAGE": "var:1"}, "var:1"),
    ({}, {}, "std:1"),
    ({}, {"KI_DEV_AGENT_IMAGE": ""}, "std:1"),
])
def test_agent_image_precedence(
    monkeypatch, values, environ, expected
):
    monkeypatch.setenv("KI_DEV_AGENT_IMAGE", "host:1")
    monkeypatch.setattr(runner_container, "image_tag", lambda: "std:1")
    assert agent_image(values, environ) == expected

@pytest.fixture
def launched(launcher, monkeypatch):
    """Jeder Launcher-Aufruf meldet sein Image."""
    monkeypatch.delenv(VARIABLE, raising=False)
    monkeypatch.setattr(runner_container, "image_tag", lambda: "std:1")
    seen = []

    def run(argv, **kwargs):
        seen.append(kwargs["env"][VARIABLE])
        return _result(stdout="bestanden")

    monkeypatch.setattr(container_module, "run_cli_turn", run)
    return seen


@pytest.fixture
def handed(monkeypatch):
    """Images der Prozesse, die die Executoren erhalten."""
    original = cli.executors
    images = []

    def executors(profile, store, *, process):
        images.append(None if process is None else process.image)
        return original(profile, store, process=process)

    monkeypatch.setattr(cli, "executors", executors)
    return images


def _profile(tmp_path, project, image=None, *, bound=1):
    path = profile(tmp_path, project, bound=bound)
    with path.open("a") as stream:
        stream.write(
            "\n[container]\nlauncher = "
            + json.dumps(str(tmp_path / "agent-container")) + "\n"
            + (f"image = {json.dumps(image)}\n" if image else "")
        )
    (project / ".beads").mkdir(exist_ok=True)
    return path


def _task(tmp_path):
    return store(tmp_path).load_record()["data"]["task"]


@pytest.mark.parametrize(("image", "variable", "expected"), [
    ("x:1", "var:1", "x:1"),
    (None, "var:1", "var:1"),
    (None, None, "std:1"),
])
def test_start_records_selected_image(
    tmp_path, project, monkeypatch, launched, handed,
    image, variable, expected,
):
    writing_mock(monkeypatch)
    if variable is not None:
        monkeypatch.setenv(VARIABLE, variable)
    start(tmp_path, _profile(tmp_path, project, image))
    assert _task(tmp_path)["agent_image"] == expected
    assert handed == [expected]
    assert launched and set(launched) == {expected}


def test_start_without_container_records_no_image(
    tmp_path, project, monkeypatch, handed,
):
    writing_mock(monkeypatch)
    monkeypatch.setenv(VARIABLE, "var:1")
    start(tmp_path, profile(tmp_path, project, bound=1))
    assert "agent_image" not in _task(tmp_path)
    assert handed == [None]


def test_resume_uses_recorded_image_despite_variable(
    tmp_path, project, monkeypatch, launched, handed,
):
    writing_mock(monkeypatch)
    monkeypatch.setenv(VARIABLE, "var:1")
    path = _profile(tmp_path, project)
    assert start(tmp_path, path)["status"] == "stopped"
    monkeypatch.setenv(VARIABLE, "var:2")
    # Das Profil nennt kein Image; es bleibt trotzdem fortsetzbar.
    path.write_text(path.read_text().replace(
        "max_agent_calls = 1", "max_agent_calls = 6"
    ))
    result = invoke(tmp_path, "resume", "r7", "--profile", str(path))
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == "finished"
    assert handed == ["var:1", "var:1"]
    assert set(launched) == {"var:1"}
    assert _task(tmp_path)["agent_image"] == "var:1"


def test_resume_profile_with_other_image_is_another_run(
    tmp_path, project, monkeypatch, launched, handed,
):
    writing_mock(monkeypatch)
    path = _profile(tmp_path, project, "x:1")
    assert start(tmp_path, path)["status"] == "stopped"
    before = store(tmp_path).record_path.read_bytes()
    path.write_text(path.read_text().replace('"x:1"', '"x:2"'))
    result = invoke(tmp_path, "resume", "r7", "--profile", str(path))
    assert result.exit_code == 2, result.output
    assert "container: anderer Lauf" in result.output
    assert handed == ["x:1"]
    assert store(tmp_path).record_path.read_bytes() == before


@pytest.mark.parametrize(("image", "variable", "expected"), [
    ("x:1", "var:2", "x:1"),
    (None, "var:2", "var:2"),
    (None, "", "std:1"),
    (None, None, "std:1"),
])
def test_legacy_run_selects_image_without_recording_it(
    tmp_path, project, monkeypatch, launched, handed,
    image, variable, expected,
):
    writing_mock(monkeypatch)
    monkeypatch.setenv(VARIABLE, "var:1")
    assert start(
        tmp_path, _profile(tmp_path, project, image)
    )["status"] == "stopped"
    record = store(tmp_path).load_record()
    del record["data"]["task"]["agent_image"]
    store(tmp_path).save_record(record)
    if variable is None:
        monkeypatch.delenv(VARIABLE)
    else:
        monkeypatch.setenv(VARIABLE, variable)
    result = invoke(tmp_path, "resume", "r7")
    assert result.exit_code == 0, result.output
    assert handed[1:] == [expected]
    assert "agent_image" not in _task(tmp_path)


@pytest.mark.parametrize("value", ["", " \t", 7, None, ["geheim:1"]])
def test_invalid_recorded_image_stops_resume(
    tmp_path, project, monkeypatch, launched, handed, value,
):
    writing_mock(monkeypatch)
    assert start(
        tmp_path, _profile(tmp_path, project, "x:1")
    )["status"] == "stopped"
    record = store(tmp_path).load_record()
    record["data"]["task"]["agent_image"] = value
    store(tmp_path).save_record(record)
    before = store(tmp_path).record_path.read_bytes()
    result = invoke(tmp_path, "resume", "r7")
    assert result.exit_code == 2, result.output
    assert "task.agent_image" in result.output
    assert "geheim" not in result.output
    assert handed == ["x:1"]
    assert store(tmp_path).record_path.read_bytes() == before
