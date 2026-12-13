"""Benannte Mount-Dateien aus ``[container] mounts``: Profil,
Launcher-Aufruf, Startprüfung und Fortsetzung."""

import json
from dataclasses import replace
from pathlib import Path

import pytest
from plumbum import local

from ki_dev.adapter.executors import ContainerProcess
from ki_dev.adapter.executors import container as container_module
from ki_dev.runner import cli
from ki_dev.runner import container as runner_container
from ki_dev.runner.container import check_mounts, container_process
from ki_dev.runner.profile import (
    ProfileError,
    _validate,
    profile_schema,
)
from tests.container_probe import patch_container_run
from tests.test_agent_container import (
    Sandbox,
    compose_files,
    mount_file,
)
from tests.test_agent_container import sandbox as sandbox
from tests.test_container_process import _result
from tests.test_runner_cli_package import invoke, profile, writing_mock
from tests.test_runner_cli_package import project as project
from tests.test_runner_cli_resume import start

# check-image besteht und bleibt im Log unsichtbar; die Image-Prüfung
# testet test_container_image_check.py.
DOUBLE = """#!/bin/sh
[ "$1" = check-image ] && exit 0
printf '%s|%s|%s|%s\\n' "$*" "$(pwd)" "$KI_DEV_AGENT_IMAGE" \\
  "${{MOUNT_PROBE-<unset>}}" >> "{log}"
{body}
"""


def _raw(mounts):
    return {
        "workdir": "/tmp",
        "access_profile": "write",
        "finalization": {
            "target_workdir": "/tmp",
            "target_ref": "HEAD",
            "commit_message": "Ergebnis",
        },
        "container": {"mounts": mounts},
    }


@pytest.mark.parametrize("mounts", [["a", "web-sitzungen", "x2"], []])
def test_schema_accepts_names_and_empty_list(mounts):
    _validate(_raw(mounts), profile_schema())


@pytest.mark.parametrize(("value", "path"), [
    ("web", "container.mounts: type"),
    ({"a": 1}, "container.mounts: type"),
    ([3], "container.mounts.0: Name einer Mount-Datei"),
    (["Web"], "container.mounts.0: Name einer Mount-Datei"),
    (["a", "../x"], "container.mounts.1: Name einer Mount-Datei"),
    (["a\n"], "container.mounts.0: Name einer Mount-Datei"),
    ([""], "container.mounts.0: Name einer Mount-Datei"),
    (["a", "a"], "container.mounts: uniqueItems"),
])
def test_schema_rejects_invalid_mounts(value, path):
    with pytest.raises(ProfileError) as error:
        _validate(_raw(value), profile_schema())
    assert str(error.value).startswith(path)


def _double(tmp_path, body="exit 0"):
    launcher = tmp_path / "launcher-bin" / "agent-container"
    launcher.parent.mkdir(exist_ok=True)
    log = tmp_path / "launcher.log"
    launcher.write_text(DOUBLE.format(log=log, body=body))
    launcher.chmod(0o755)
    return launcher


def _calls(tmp_path):
    log = tmp_path / "launcher.log"
    if not log.exists():
        return []
    return [line.split("|") for line in log.read_text().splitlines()]


def _mounts(argv):
    return [
        argv[i + 1] for i, arg in enumerate(argv) if arg == "--mount"
    ]


@pytest.fixture
def recorded(monkeypatch):
    """Launcher-Aufrufe der Agenten und Prüfbefehle."""
    seen = []

    def run(argv, **kwargs):
        seen.append(argv)
        return _result(stdout="bestanden")

    patch_container_run(monkeypatch, run)
    return seen


def test_command_places_mounts_before_run(tmp_path, recorded):
    process = ContainerProcess(
        tmp_path / "agent-container", "x:1", mounts=("a", "b")
    )
    process(["codex", "exec"], stdin="", cwd=tmp_path)
    process(["python", "-c", "print(2)"], stdin="", cwd=tmp_path)
    assert len(recorded) == 3
    for argv in recorded:
        assert _mounts(argv) == ["a", "b"]
        assert argv.index("--mount") < argv.index("run")
    assert recorded[1][-3:] == ["run", "codex", "exec"]
    assert recorded[2][-4:] == ["run", "python", "-c", "print(2)"]


@pytest.mark.parametrize("values", [{}, {"mounts": []}])
def test_command_without_mounts_is_unchanged(tmp_path, values):
    plain = ContainerProcess(tmp_path / "agent-container", "x:1")
    empty = container_process(
        {"launcher": str(_double(tmp_path)), **values}, "x:1"
    )
    command = (["run-me"], tmp_path, "n", {"FOO": "1"})
    assert empty == replace(plain, launcher=empty.launcher)
    assert "--mount" not in empty._command(*command)
    assert plain._command(*command) == [
        str(plain.launcher), "--workdir", str(tmp_path), "--name", "n",
        "--env", "FOO", "run", "run-me",
    ]
    assert _calls(tmp_path) == []


def test_replaced_processes_keep_mounts(tmp_path):
    process = ContainerProcess(
        tmp_path / "agent-container", "x:1", mounts=("a",)
    )
    for changed in (
        replace(process, beads_source=tmp_path),
        replace(process, worktree_readonly=True),
    ):
        assert changed.mounts == ("a",)
        command = changed._command(["x"], tmp_path, "n", {})
        assert _mounts(command) == ["a"]


def test_check_passes_from_launcher_dir_with_host_env(
    tmp_path, monkeypatch
):
    launcher = _double(tmp_path)
    monkeypatch.setenv("KI_DEV_AGENT_IMAGE", "host:1")
    monkeypatch.setenv("MOUNT_PROBE", "host")
    monkeypatch.chdir(tmp_path)
    process = container_process(
        {"launcher": str(launcher), "mounts": ["a", "b"]}, "x:1"
    )
    assert process.mounts == ("a", "b")
    assert _calls(tmp_path) == [
        ["--mount a --mount b image", str(launcher.parent), "x:1",
         "host"],
    ]


def test_check_keeps_relative_launcher_stable(tmp_path, monkeypatch):
    launcher = _double(tmp_path)
    monkeypatch.chdir(tmp_path)
    check_mounts(
        Path("launcher-bin/agent-container"), "x:1", ("a",)
    )
    assert _calls(tmp_path)[0][1] == str(launcher.parent)


@pytest.mark.parametrize(("body", "expected"), [
    ("echo \"agent-container: unknown mount 'nope' in /m\" >&2\n"
     "echo zweite >&2\nexit 2",
     "container.mounts: Launcher lehnt ab (Exit 2): agent-container: "
     "unknown mount 'nope' in /m; Namen zeigt: agent-container mounts"),
    ("printf '\\n  \\n\\033[31mmehr\\001deutig\\033[0m\\n' >&2\nexit 2",
     "container.mounts: Launcher lehnt ab (Exit 2): mehrdeutig; "
     "Namen zeigt: agent-container mounts"),
    ("exit 2",
     "container.mounts: Launcher lehnt ab (Exit 2): keine "
     "Fehlerausgabe; Namen zeigt: agent-container mounts"),
    ("echo 'HOME: unbound variable' >&2\nexit 1",
     "container.mounts: Startprüfung endete mit Exit 1: "
     "HOME: unbound variable"),
])
def test_check_reports_rejection_and_other_exit(
    tmp_path, body, expected
):
    launcher = _double(tmp_path, body)
    with pytest.raises(ValueError) as error:
        check_mounts(launcher, "x:1", ("nope",))
    assert str(error.value) == expected


def test_check_bounds_long_stderr_line(tmp_path):
    launcher = _double(
        tmp_path, "printf 'A%.0s' $(seq 400) >&2\nexit 2"
    )
    with pytest.raises(ValueError) as error:
        check_mounts(launcher, "x:1", ("a",))
    line = str(error.value).split("(Exit 2): ", 1)[1].split(";")[0]
    assert line == "A" * 150 + "…(+100)…" + "A" * 150


def test_check_timeout_is_own_error(tmp_path, monkeypatch):
    monkeypatch.setattr(runner_container, "MOUNT_CHECK_TIMEOUT_S", 0.2)
    launcher = _double(tmp_path, "exec sleep 5")
    with pytest.raises(
        ValueError, match=r"^container.mounts: Startprüfung über 0.2 s$"
    ):
        check_mounts(launcher, "x:1", ("a",))


@pytest.mark.parametrize("kind", ["not-executable", "missing"])
def test_check_start_error_is_own_error(tmp_path, kind):
    launcher = tmp_path / "agent-container"
    if kind == "not-executable":
        launcher.write_text("#!/bin/sh\nexit 0\n")
    with pytest.raises(
        ValueError,
        match=r"^container.mounts: Launcher .* nicht startbar \(\w+\)$",
    ):
        check_mounts(launcher, "x:1", ("a",))


def _profile(tmp_path, project, launcher, mounts, *, prepare=False):
    path = profile(tmp_path, project, bound=1)
    with path.open("a") as stream:
        stream.write(
            f"\n[container]\nlauncher = {json.dumps(str(launcher))}\n"
            f"mounts = {json.dumps(mounts)}\n"
        )
        if prepare:
            stream.write('[[prepare]]\nargv = ["true"]\n')
    (project / ".beads").mkdir(exist_ok=True)
    return path


def test_run_passes_mounts_to_prepare_checks_and_resume(
    tmp_path, project, monkeypatch, recorded
):
    writing_mock(monkeypatch)
    launcher = _double(tmp_path)
    path = _profile(
        tmp_path, project, launcher, ["a", "b"], prepare=True
    )
    assert start(tmp_path, path)["status"] == "stopped"
    started = len(_calls(tmp_path))
    # prepare und [[tests]] laufen beim Start über denselben Prozess.
    assert any(argv[-2:] == ["run", "true"] for argv in recorded)
    assert any(argv[-2:] == ["-c", "print(2)"] for argv in recorded)
    path.unlink()
    result = invoke(tmp_path, "resume", "r7")
    assert result.exit_code == 0, result.output
    calls = _calls(tmp_path)
    assert started >= 1 and len(calls) > started
    assert {call[0] for call in calls} == {"--mount a --mount b image"}
    for argv in recorded:
        assert _mounts(argv) == ["a", "b"]
        assert argv.index("--mount") < argv.index("run")


def test_invalid_mounts_stop_start_before_any_process(
    tmp_path, project, monkeypatch
):
    launcher = _double(tmp_path)

    def forbidden(*args, **kwargs):
        pytest.fail("Ungültige Mounts müssen vor dem Lauf scheitern")

    monkeypatch.setattr(cli, "read_issue", forbidden)
    monkeypatch.setattr(cli, "executors", forbidden)
    monkeypatch.setattr(container_module, "run_cli_turn", forbidden)
    path = _profile(tmp_path, project, launcher, ["Web"])
    result = invoke(tmp_path, "start", "x-1", "--profile", str(path))
    assert result.exit_code == 2, result.output
    assert "container.mounts.0" in result.output
    assert _calls(tmp_path) == []
    assert not (tmp_path / "runs").exists()


def test_rejected_mount_stops_start_before_any_process(
    tmp_path, project, monkeypatch
):
    launcher = _double(tmp_path, "echo 'unknown mount' >&2\nexit 2")

    def forbidden(*args, **kwargs):
        pytest.fail("Abgelehnte Mounts dürfen keinen Lauf starten")

    monkeypatch.setattr(cli, "read_issue", forbidden)
    monkeypatch.setattr(cli, "executors", forbidden)
    monkeypatch.setattr(container_module, "run_cli_turn", forbidden)
    path = _profile(tmp_path, project, launcher, ["nope"])
    result = invoke(tmp_path, "start", "x-1", "--profile", str(path))
    assert result.exit_code == 2, result.output
    assert (
        "container.mounts: Launcher lehnt ab (Exit 2)" in result.output
    )
    assert not (tmp_path / "runs").exists()


@pytest.fixture
def host_launcher(sandbox: Sandbox, monkeypatch):
    """Echtes scripts/agent-container mit Docker-Stub als Host."""
    monkeypatch.delenv("KI_DEV_AGENT_CONTAINER", raising=False)
    # Plumbum ergänzt jeden Aufruf um seine Kopie der Umgebung.
    monkeypatch.delitem(
        local.env, "KI_DEV_AGENT_CONTAINER", raising=False
    )
    monkeypatch.delenv("KI_DEV_AGENT_IMAGE", raising=False)
    for variable, value in {
        "PATH": f"{sandbox.bin}:/usr/bin:/bin",
        "HOME": str(sandbox.auth),
        "KI_DEV_AGENT_AUTH_HOME": str(sandbox.auth),
        "FAKE_LOG": str(sandbox.log),
        "XDG_CONFIG_HOME": str(sandbox.config),
        "XDG_CACHE_HOME": str(sandbox.cache),
        "XDG_STATE_HOME": str(sandbox.state),
    }.items():
        monkeypatch.setenv(variable, value)
    return sandbox.repo / "scripts/agent-container"


def test_real_launcher_checks_names(host_launcher):
    check_mounts(host_launcher, "x:1", ("devkit",))
    with pytest.raises(ValueError) as error:
        check_mounts(host_launcher, "x:1", ("nope",))
    assert str(error.value).startswith(
        "container.mounts: Launcher lehnt ab (Exit 2): "
        "agent-container: unknown mount 'nope' in "
    )


def _worktree(tmp_path):
    main = tmp_path / "ziel"
    main.mkdir()
    git = local["git"]["-C", str(main)]
    git("init", "-q", "-b", "main")
    git("-c", "user.name=t", "-c", "user.email=t@e",
        "commit", "-q", "--allow-empty", "-m", "start")
    bau = tmp_path / "bau"
    git("worktree", "add", "-q", "--detach", str(bau), "main")
    return bau.resolve()


def test_real_launcher_brings_mount_file_into_compose(
    sandbox, host_launcher, tmp_path, monkeypatch
):
    bau = _worktree(tmp_path)
    # Das nachgestellte docker gibt nichts aus; die Paketprüfung nicht.
    patch_container_run(monkeypatch, container_module.run_cli_turn)
    process = ContainerProcess(host_launcher, "x:1", mounts=("devkit",))
    result = process(["true"], stdin="", cwd=bau)
    assert result.error is None, result.stderr
    args = sandbox.logged("args")
    assert mount_file(sandbox, "devkit") in compose_files(args)
    assert args[-1] == "true"
