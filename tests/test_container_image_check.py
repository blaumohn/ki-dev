"""Startprüfung des Agent-Images: ``check_image`` vor dem ersten
Agentenaufruf bei start und resume, für jede Image-Quelle."""

import json

import pytest

from ki_dev.adapter.executors import container as container_module
from ki_dev.package_digest import PACKAGE_DIR
from ki_dev.runner import cli
from ki_dev.runner import container as runner_container
from ki_dev.runner.container import check_image, container_process
from tests.agent_container_fakes import deps_label
from tests.test_agent_container import Sandbox
from tests.test_agent_container import sandbox as sandbox
from tests.test_agent_container_image_check import FAKE_DOCKER_CHECK
from tests.test_container_mounts import (
    _calls,
)
from tests.test_container_mounts import (
    host_launcher as host_launcher,
)
from tests.test_container_mounts import (
    recorded as recorded,
)
from tests.test_runner_cli_package import invoke, profile, writing_mock
from tests.test_runner_cli_package import project as project
from tests.test_runner_cli_resume import start

VARIABLE = "KI_DEV_AGENT_IMAGE"
MISSING = (
    "agent-container: Agent-Image {image} fehlt; bauen mit: "
    "KI_DEV_AGENT_IMAGE={image} /repo/scripts/agent-container build"
)


def _profile(tmp_path, project, launcher, image=None):
    path = profile(tmp_path, project, bound=1)
    lines = [
        "", "[container]", f"launcher = {json.dumps(str(launcher))}"
    ]
    if image is not None:
        lines.append(f"image = {json.dumps(image)}")
    with path.open("a") as stream:
        stream.write("\n".join(lines) + "\n")
    (project / ".beads").mkdir(exist_ok=True)
    return path


def _logging_double(tmp_path, body="exit 0"):
    """Double: ``body`` antwortet auf check-image (mit Tag im Log),
    alle anderen Aufrufe enden mit Exit 0."""
    launcher = tmp_path / "check-bin" / "agent-container"
    launcher.parent.mkdir(exist_ok=True)
    log = tmp_path / "check.log"
    launcher.write_text(
        "#!/bin/sh\n"
        f'[ "$1" = check-image ] || exit 0\n'
        f'printf \'%s|%s\\n\' "$*" "${VARIABLE}" >> "{log}"\n'
        f"{body}\n"
    )
    launcher.chmod(0o755)
    return launcher, log


def _missing_body(image):
    """Exit 4 wie der Launcher: Meldung mit Tag, dann Zusatzzeilen."""
    return (
        f'echo "{MISSING.format(image=image)}" >&2\n'
        'echo "Image-Tag: x" >&2\necho "Baubefehl: y" >&2\nexit 4'
    )


def _check_calls(log):
    return log.read_text().splitlines() if log.exists() else []


def _forbid_agents(monkeypatch, *, issue=True):
    def forbidden(*args, **kwargs):
        pytest.fail("Ohne Image startet weder Agent noch Prüfbefehl")

    if issue:
        monkeypatch.setattr(cli, "read_issue", forbidden)
    monkeypatch.setattr(cli, "executors", forbidden)
    monkeypatch.setattr(container_module, "run_cli_turn", forbidden)


def test_missing_image_stops_start_before_any_process(
    tmp_path, project, monkeypatch
):
    _forbid_agents(monkeypatch)
    launcher, _ = _logging_double(tmp_path, _missing_body("x:1"))
    path = _profile(tmp_path, project, launcher, image="x:1")
    result = invoke(tmp_path, "start", "x-1", "--profile", str(path))
    assert result.exit_code == 2, result.output
    first = result.output.splitlines()[0]
    assert first.startswith("container.image: agent-container: ")
    assert "Agent-Image x:1 fehlt" in first
    assert "KI_DEV_AGENT_IMAGE=x:1 /repo/scripts/" in first
    assert first.endswith("agent-container build")
    assert "Baubefehl: y" not in result.output
    assert not (tmp_path / "runs").exists()


def test_missing_image_stops_resume_before_next_agent_call(
    tmp_path, project, monkeypatch, recorded
):
    writing_mock(monkeypatch)
    launcher, log = _logging_double(tmp_path)
    path = _profile(tmp_path, project, launcher, image="x:1")
    assert start(tmp_path, path)["status"] == "stopped"
    started = len(_check_calls(log))
    assert started >= 1
    agent_calls = len(recorded)
    # resume liest den Bead vor der Prüfung; Agenten erst danach.
    _forbid_agents(monkeypatch, issue=False)
    head, _, _ = launcher.read_text().rpartition("exit 0\n")
    launcher.write_text(head + _missing_body("x:1") + "\n")
    result = invoke(tmp_path, "resume", "r7")
    assert result.exit_code == 2, result.output
    assert "container.image: agent-container: " in result.output
    assert "Agent-Image x:1 fehlt" in result.output
    assert len(_check_calls(log)) == started + 1
    assert len(recorded) == agent_calls


def test_present_image_starts_unchanged(
    tmp_path, project, monkeypatch, recorded
):
    writing_mock(monkeypatch)
    launcher, log = _logging_double(tmp_path)
    path = _profile(tmp_path, project, launcher, image="x:1")
    assert start(tmp_path, path)["status"] == "stopped"
    assert set(_check_calls(log)) == {"check-image|x:1"}
    assert recorded


@pytest.mark.parametrize("source", ["profile", "variable", "standard"])
def test_every_image_source_is_checked(
    tmp_path, project, monkeypatch, recorded, source
):
    writing_mock(monkeypatch)
    monkeypatch.delenv(VARIABLE, raising=False)
    monkeypatch.setattr(runner_container, "image_tag", lambda: "std:1")
    if source == "variable":
        monkeypatch.setenv(VARIABLE, "var:1")
    launcher, log = _logging_double(tmp_path)
    image = "prof:1" if source == "profile" else None
    path = _profile(tmp_path, project, launcher, image=image)
    assert start(tmp_path, path)["status"] == "stopped"
    expected = {"profile": "prof:1", "variable": "var:1",
                "standard": "std:1"}[source]
    assert set(_check_calls(log)) == {f"check-image|{expected}"}


def test_docker_unreachable_is_own_message(tmp_path):
    launcher, _ = _logging_double(
        tmp_path,
        'echo "agent-container: Docker nicht erreichbar: weg" >&2\n'
        'echo "zweite Zeile" >&2\nexit 3',
    )
    with pytest.raises(ValueError) as error:
        check_image(launcher, "x:1")
    assert str(error.value) == (
        "container.image: Docker nicht erreichbar: "
        "agent-container: Docker nicht erreichbar: weg"
    )


@pytest.mark.parametrize("code", [1, 2, 127])
def test_other_exit_codes_are_generic(tmp_path, code):
    launcher, _ = _logging_double(
        tmp_path,
        f"echo 'Verweigert' >&2\necho zweite >&2\nexit {code}",
    )
    with pytest.raises(ValueError) as error:
        check_image(launcher, "x:1")
    message = str(error.value)
    assert message == (
        "container.image: Startprüfung endete mit Exit "
        f"{code}: Verweigert"
    )
    assert "fehlt" not in message
    assert "Docker nicht erreichbar" not in message


def test_stale_image_is_own_message(tmp_path):
    launcher, _ = _logging_double(
        tmp_path,
        'echo "agent-container: Agent-Image x:1 ist veraltet" >&2\n'
        'echo "Baubefehl: y" >&2\nexit 5',
    )
    with pytest.raises(ValueError) as error:
        check_image(launcher, "x:1")
    assert str(error.value) == (
        "container.image: Image veraltet: "
        "agent-container: Agent-Image x:1 ist veraltet"
    )


def test_timeout_is_own_message(tmp_path, monkeypatch):
    monkeypatch.setattr(runner_container, "IMAGE_CHECK_TIMEOUT_S", 0.3)
    launcher, _ = _logging_double(tmp_path, "exec sleep 5")
    with pytest.raises(ValueError) as error:
        check_image(launcher, "x:1")
    assert str(error.value) == (
        "container.image: Startprüfung über 0.3 s"
    )


def test_unstartable_launcher_is_own_message(tmp_path):
    launcher = tmp_path / "agent-container"
    launcher.write_text("#!/bin/sh\nexit 0\n")
    with pytest.raises(
        ValueError,
        match=r"^container.image: Launcher .* nicht startbar \(\w+\)$",
    ):
        check_image(launcher, "x:1")


def test_check_runs_without_mounts_after_launcher_check(tmp_path):
    with pytest.raises(
        ValueError, match=r"^container.launcher: .* fehlt"
    ):
        container_process(
            {"launcher": str(tmp_path / "fehlt")}, "x:1"
        )
    launcher, log = _logging_double(tmp_path)
    process = container_process({"launcher": str(launcher)}, "x:1")
    assert process is not None and process.mounts == ()
    assert _check_calls(log) == ["check-image|x:1"]
    assert _calls(tmp_path) == []


@pytest.fixture
def real_docker(sandbox: Sandbox):
    sandbox.add_executable(
        sandbox.bin / "docker", FAKE_DOCKER_CHECK.split("\n", 1)[1]
    )
    # Label passend zum ki_dev dieses Prozesses (PACKAGE_DIR).
    (sandbox.log / "deps").write_text(
        deps_label(PACKAGE_DIR.parents[1] / "pyproject.toml")
    )
    return sandbox


# [real] das echte scripts/agent-container mit gefälschtem Docker
def test_real_launcher_reports_missing_image(
    real_docker, host_launcher
):
    (real_docker.log / "inspect-error").write_text(
        "Error: No such image\n"
    )
    with pytest.raises(ValueError) as error:
        container_process({"launcher": str(host_launcher)}, "x:1")
    message = str(error.value)
    assert message.startswith(
        "container.image: agent-container: Agent-Image x:1 fehlt; "
        "bauen mit: KI_DEV_AGENT_IMAGE=x:1 "
    )
    assert message.endswith("/scripts/agent-container build")
    assert "\n" not in message


def test_real_launcher_accepts_present_image(
    real_docker, host_launcher
):
    values = {"launcher": str(host_launcher)}
    process = container_process(values, "x:1")
    assert process is not None
    assert (real_docker.log / "image-calls").read_text().endswith(
        " x:1\n"
    )


def test_real_launcher_reports_stale_image(real_docker, host_launcher):
    (real_docker.log / "bd-commit").write_text("0123456789")
    with pytest.raises(ValueError) as error:
        container_process({"launcher": str(host_launcher)}, "x:1")
    message = str(error.value)
    assert message.startswith(
        "container.image: Image veraltet: agent-container: "
        "Agent-Image x:1 ist veraltet (bd 0123456, gepinnt "
    )
    assert message.endswith("/scripts/agent-container build")


def test_real_launcher_reports_docker_unreachable(
    real_docker, host_launcher
):
    (real_docker.log / "inspect-error").write_text("Cannot connect\n")
    (real_docker.log / "info-exit").write_text("1")
    with pytest.raises(ValueError) as error:
        container_process({"launcher": str(host_launcher)}, "x:1")
    assert str(error.value) == (
        "container.image: Docker nicht erreichbar: "
        "agent-container: Docker nicht erreichbar: Cannot connect"
    )


def test_check_names_package_of_running_process(tmp_path, monkeypatch):
    """Wie der Executor: check-image vergleicht mit PACKAGE_DIR."""
    monkeypatch.setenv("KI_DEV_AGENT_PACKAGE", "/anderes/ki_dev")
    seen = tmp_path / "package"
    launcher, _ = _logging_double(
        tmp_path, f'echo "$KI_DEV_AGENT_PACKAGE" > "{seen}"'
    )
    check_image(launcher, "x:1")
    assert seen.read_text() == f"{PACKAGE_DIR}\n"


def test_real_launcher_reports_deviating_deps(
    real_docker, host_launcher
):
    (real_docker.log / "deps").write_text("f" * 64)
    with pytest.raises(ValueError) as error:
        container_process({"launcher": str(host_launcher)}, "x:1")
    assert str(error.value).startswith(
        "container.image: Image veraltet: agent-container: "
        "Agent-Image x:1 passt nicht zu ki_dev (Label ki-dev.deps "
        "ffffffffffff, ki_dev "
    )
