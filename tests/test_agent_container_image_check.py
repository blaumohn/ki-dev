"""check-image und Vorprüfung in shell/run: Image fehlt, kein pull."""

from __future__ import annotations

import shutil

import pytest
import yaml

from ki_dev.agent_image_sources import source_image_tag
from ki_dev.tool_versions import load_tool_versions
from tests.agent_container_fakes import deps_label
from tests.test_agent_container import FAKE_DOCKER, ROOT, _worktree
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
LABEL_FORMAT = (
    '{{index .Config.Labels "ki-dev.bd-commit"}}|'
    '{{index .Config.Labels "ki-dev.deps"}}'
)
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
    assert source_image_tag(box.repo) in first
    assert "KI_DEV_AGENT_IMAGE=" not in first
    assert f"{box.repo}/scripts/agent-container build" in first


@pytest.mark.parametrize("command", COMMANDS)
def test_installed_runtime_names_checkout_not_its_copy(box, command):
    (box.repo.parent / "runtime.json").write_text("{}")
    site = box.repo.parent / "venv/lib/python3.12/site-packages"
    (site / "ki_dev").mkdir(parents=True)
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
    for code in ("Exit 0", "Exit 1", "Exit 3", "Exit 4", "Exit 5"):
        assert code in stdout
    assert "ki-dev.deps" in stdout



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


def deps_mismatch(box):
    (box.log / "deps").write_text("f" * 64)


@pytest.mark.parametrize("command", COMMANDS)
def test_matching_deps_label_passes(box, command):
    box.run(*command)
    assert box.logged("image-calls") == [INSPECT]


@pytest.mark.parametrize("command", COMMANDS)
def test_deviating_deps_label_exits_5_with_both_values(box, command):
    deps_mismatch(box)
    _, _, stderr = box.run(*command, retcode=5)
    first = stderr.splitlines()[0]
    own = deps_label(ROOT / "pyproject.toml")
    assert f"Label ki-dev.deps {'f' * 12}, ki_dev {own[:12]}" in first
    assert own[:13] not in first
    launcher = str(box.repo / "scripts/agent-container")
    assert first.endswith(
        f"KI_DEV_AGENT_IMAGE=ki-dev-agent:test {launcher} build"
    )
    assert box.logged("image-calls") == [INSPECT]
    no_compose(box)


def test_missing_deps_label_exits_5(box):
    (box.log / "deps").unlink()
    _, _, stderr = box.run("check-image", retcode=5)
    assert "Label ki-dev.deps fehlt" in stderr


def test_chosen_image_with_deviating_label_exits_5(box):
    deps_mismatch(box)
    _, _, stderr = box.run(
        "check-image", retcode=5, env={"KI_DEV_AGENT_IMAGE": "eigen:1"}
    )
    assert "Agent-Image eigen:1 passt nicht zu ki_dev" in stderr


def test_workdir_with_own_package_compares_its_pyproject(
    box, tmp_path
):
    _, workdir = _worktree(tmp_path)
    (workdir / "src/ki_dev").mkdir(parents=True)
    pyproject = (ROOT / "pyproject.toml").read_text()
    (workdir / "pyproject.toml").write_text(
        pyproject.replace(
            "dependencies = [", 'dependencies = ["neu",', 1
        )
    )
    _, _, stderr = box.run(
        "--workdir", str(workdir), "run", "true", retcode=5
    )
    assert deps_label(workdir / "pyproject.toml")[:12] in stderr
    no_compose(box)


@pytest.mark.parametrize("command", COMMANDS)
def test_undeterminable_digest_exits_1_naming_path(box, command):
    (box.repo / "pyproject.toml").unlink()
    _, _, stderr = box.run(*command, retcode=1)
    assert f"{box.repo.resolve()}/src/ki_dev" in stderr
    assert "Traceback" not in stderr
    no_compose(box)


def test_missing_package_stops_before_docker(box):
    shutil.rmtree(box.repo / "src/ki_dev")
    _, _, stderr = box.run("check-image", retcode=1)
    assert "Paket ki_dev des Launchers nicht gefunden" in stderr
    assert not (box.log / "image-calls").exists()


def test_missing_image_wins_over_undeterminable_digest(box):
    (box.repo / "pyproject.toml").unlink()
    image_missing(box)
    box.run("check-image", retcode=4)
