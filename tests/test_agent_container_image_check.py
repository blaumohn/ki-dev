"""check-image und Vorprüfung in shell/run: Image fehlt, kein pull."""

from __future__ import annotations

import shutil

import pytest
import yaml

from ki_dev.tool_versions import image_tag, load_tool_versions
from tests.test_agent_container import FAKE_DOCKER, ROOT
from tests.test_agent_container import sandbox as sandbox  # noqa: F401

# Steuerbarer Fall: `image inspect` scheitert mit der Meldung aus
# inspect-error; `info` endet mit dem Exitcode aus info-exit (Daemon
# erreichbar, wenn die Datei fehlt).
FAKE_DOCKER_CHECK = """#!/bin/sh
if [ "$1" = info ]; then
  echo "$*" >> "$FAKE_LOG/info-calls"
  exit "$(cat "$FAKE_LOG/info-exit" 2>/dev/null || echo 0)"
fi
if [ "$1 $2" = "image inspect" ] &&
   [ -f "$FAKE_LOG/inspect-error" ]; then
  echo "$*" >> "$FAKE_LOG/image-calls"
  cat "$FAKE_LOG/inspect-error" >&2
  exit 1
fi
""" + FAKE_DOCKER.split("\n", 1)[1]

# shell und run brauchen im Normalmodus ein gewähltes Repo.
COMMANDS = [
    ["check-image"],
    ["-m", "devkit", "shell"],
    ["-m", "devkit", "run", "true"],
]
LABEL_FORMAT = '{{index .Config.Labels "ki-dev.bd-commit"}}'
INSPECT = f"image inspect --format {LABEL_FORMAT} ki-dev-agent:test"
PINNED = load_tool_versions()["BD_COMMIT"]
NO_NEW_COMPOSE = ("args", "config-args")


@pytest.fixture
def box(sandbox):  # noqa: F811
    sandbox.add_executable(
        sandbox.bin / "docker", FAKE_DOCKER_CHECK.split("\n", 1)[1]
    )
    return sandbox


def image_missing(box):
    (box.log / "inspect-error").write_text("Error: No such image\n")


def docker_down(box, message):
    (box.log / "inspect-error").write_text(message)
    (box.log / "info-exit").write_text("1")


def no_compose(box):
    for name in NO_NEW_COMPOSE:
        assert not (box.log / name).exists()


@pytest.mark.parametrize("command", COMMANDS)
def test_missing_image_exits_4_with_tag_and_build_command(box, command):
    image_missing(box)
    _, _, stderr = box.run(*command, retcode=4)
    first = stderr.splitlines()[0]
    launcher = str(box.repo / "scripts/agent-container")
    assert "ki-dev-agent:test" in first
    build = f"KI_DEV_AGENT_IMAGE=ki-dev-agent:test {launcher} build"
    assert build in first
    assert "Registry" in stderr
    assert "pull" not in first
    no_compose(box)


def test_derived_tag_needs_no_environment_prefix(box):
    image_missing(box)
    _, _, stderr = box.run(
        "check-image", retcode=4, env={"KI_DEV_AGENT_IMAGE": ""}
    )
    first = stderr.splitlines()[0]
    assert image_tag() in first
    assert "KI_DEV_AGENT_IMAGE=" not in first
    assert f"{box.repo}/scripts/agent-container build" in first


@pytest.mark.parametrize("command", COMMANDS)
def test_installed_runtime_names_checkout_not_its_copy(box, command):
    (box.repo.parent / "runtime.json").write_text("{}")
    image_missing(box)
    _, _, stderr = box.run(*command, retcode=4)
    first = stderr.splitlines()[0]
    assert "im ki-dev-Checkout" in first
    assert "ki-dev-agent:test" in first
    assert str(box.repo) not in stderr
    assert str(box.repo.parent) not in stderr
    no_compose(box)


def test_compose_never_pulls_the_agent_image():
    compose = yaml.safe_load((ROOT / "compose.yaml").read_text())
    assert compose["services"]["agent"]["pull_policy"] == "never"


@pytest.mark.parametrize("command", COMMANDS)
def test_unreachable_docker_exits_3_naming_docker(box, command):
    docker_down(
        box,
        "Cannot connect to the Docker daemon at unix:///x.sock.\n"
        "Is the docker daemon running?\n",
    )
    _, _, stderr = box.run(*command, retcode=3)
    assert "Docker nicht erreichbar" in stderr
    assert "Cannot connect to the Docker daemon at unix" in stderr
    assert "Is the docker daemon running?" not in stderr
    assert "fehlt" not in stderr
    no_compose(box)


@pytest.mark.parametrize("command", COMMANDS)
def test_docker_missing_from_path_exits_3(box, command):
    if shutil.which("docker", path="/usr/bin:/bin"):
        pytest.skip("docker liegt in /usr/bin oder /bin")
    (box.bin / "docker").unlink()
    _, _, stderr = box.run(*command, retcode=3)
    assert "Docker nicht erreichbar" in stderr
    assert "PATH" in stderr
    no_compose(box)


def test_unreachable_docker_without_message_still_reports(box):
    docker_down(box, "")
    _, _, stderr = box.run("check-image", retcode=3)
    assert "Docker nicht erreichbar" in stderr
    assert stderr.strip()


def test_present_image_costs_one_docker_call(box):
    box.run("check-image")
    assert box.logged("image-calls") == [INSPECT]
    assert not (box.log / "info-calls").exists()
    no_compose(box)


@pytest.mark.parametrize("command", COMMANDS[1:])
def test_present_image_starts_compose(box, command):
    box.run(*command)
    assert box.logged("image-calls")[0] == INSPECT
    assert "run" in box.logged("args")


@pytest.mark.parametrize("command", [["mounts"], ["image"]])
def test_other_commands_do_not_check_the_image(box, command):
    image_missing(box)
    box.run(*command)
    assert not (box.log / "image-calls").exists()


def test_image_command_prints_tag_when_image_is_missing(box):
    image_missing(box)
    _, stdout, _ = box.run("image")
    assert stdout == "ki-dev-agent:test\n"


def test_help_names_check_image_and_exit_codes(box):
    _, stdout, _ = box.run("--help")
    assert "check-image" in stdout
    for code in ("Exit 0", "Exit 3", "Exit 4", "Exit 5"):
        assert code in stdout



def stale_label(box, label):
    (box.log / "bd-commit").write_text(label)


@pytest.mark.parametrize("command", COMMANDS)
def test_stale_bd_label_exits_5_with_both_commits_and_build_command(
    box, command
):
    stale_label(box, "0123456789abcdef")
    _, _, stderr = box.run(*command, retcode=5)
    first = stderr.splitlines()[0]
    launcher = str(box.repo / "scripts/agent-container")
    assert "Agent-Image ki-dev-agent:test ist veraltet" in first
    assert f"bd 0123456, gepinnt {PINNED[:7]}" in first
    assert "0123456789" not in first
    assert first.endswith(
        f"KI_DEV_AGENT_IMAGE=ki-dev-agent:test {launcher} build"
    )
    assert box.logged("image-calls") == [INSPECT]
    assert not (box.log / "info-calls").exists()
    no_compose(box)


def test_image_without_bd_label_is_stale(box):
    stale_label(box, "")
    _, _, stderr = box.run("check-image", retcode=5)
    assert f"bd ohne Label, gepinnt {PINNED[:7]}" in stderr


def test_unreadable_pinned_commit_stops_before_compose(box):
    (box.repo / "src/ki_dev/tool-versions.json").unlink()
    _, _, stderr = box.run(*COMMANDS[2], retcode=1)
    assert "gepinnte bd-Fassung nicht lesbar" in stderr
    no_compose(box)
