"""ki-dev startet Executor und Prüfbefehle über den Launcher (j3vc)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from ki_dev.adapter.contract import AgentTurnError
from ki_dev.adapter.executors import ClaudeCliAdapter, ContainerProcess
from ki_dev.adapter.executors import base as base_module
from ki_dev.adapter.executors import container as container_module
from ki_dev.adapter.executors.contract import (
    Effort,
    TurnBudget,
    TurnRequest,
    TurnResult,
    TurnStatus,
)
from ki_dev.deltas import checkpoint_git_step
from ki_dev.ops.git.support import _git

LAUNCHER = Path("/rt/agent-container")


def _result(status=TurnStatus.OK, stdout="", error=None):
    return TurnResult(
        status=status,
        exit_code=0 if status is TurnStatus.OK else 1,
        stdout=stdout,
        stderr="",
        argv=(),
        duration_s=0.0,
        error=error,
    )


@pytest.fixture
def calls(monkeypatch):
    seen = []

    def run(argv, **kwargs):
        seen.append((argv, kwargs))
        return _result()

    monkeypatch.setattr(container_module, "run_cli_turn", run)
    return seen


def test_cli_call_gets_launcher_workdir_and_only_call_env(
    calls, tmp_path
):
    process = ContainerProcess(LAUNCHER, "agent:test")
    process(
        ["claude", "-p"],
        stdin="auftrag",
        timeout_s=5,
        cwd=tmp_path,
        env={"B": "2", "A": "1"},
    )
    argv, kwargs = calls[1]
    name = argv[argv.index("--name") + 1]
    assert argv == [
        str(LAUNCHER),
        "--workdir",
        str(tmp_path),
        "--name",
        name,
        "--env",
        "A",
        "--env",
        "B",
        "run",
        "claude",
        "-p",
    ]
    assert kwargs["stdin"] == "auftrag"
    assert kwargs["env"] == {
        "B": "2", "A": "1", "KI_DEV_AGENT_IMAGE": "agent:test",
    }
    assert "cwd" not in kwargs


def test_adapter_call_and_version_probe_run_in_container(
    calls, tmp_path
):
    adapter = ClaudeCliAdapter(
        runner=ContainerProcess(LAUNCHER, "agent:test")
    )
    request = TurnRequest(
        session_id="s",
        message="m",
        model="sonnet",
        effort=Effort.MEDIUM,
        workdir=tmp_path,
        env={},
    )
    adapter.probe_executed_version(request, 1.0)
    adapter.send_turn(request)
    assert all(argv[0] == str(LAUNCHER) for argv, _ in calls)
    assert calls[1][0][-2:] == ["claude", "--version"]
    assert "--workdir" in calls[2][0]


def _metered_request(workdir, process, timeout_s):
    return TurnRequest(
        session_id="s",
        message="m",
        model="sonnet",
        effort=Effort.MEDIUM,
        workdir=workdir,
        budget=TurnBudget(timeout_s=timeout_s),
        process=process,
    )


def _timed_launcher(monkeypatch, *steps):
    elapsed = 0.0
    clock = SimpleNamespace(monotonic=lambda: elapsed)
    monkeypatch.setattr(base_module, "time", clock)
    monkeypatch.setattr(container_module, "time", clock)
    responses = iter(steps)
    calls = []

    def run(argv, *, timeout_s, **_kwargs):
        nonlocal elapsed
        calls.append((argv, timeout_s))
        duration, result = next(responses)
        elapsed += duration
        return result

    monkeypatch.setattr(container_module, "run_cli_turn", run)
    return calls


def _unexpected_process(*_args, **_kwargs):
    pytest.fail("Der Adapter muss request.process verwenden")


@pytest.mark.parametrize(
    ("total", "visibility_s", "launcher_limits"),
    [(90.0, 12.0, [60.0, 48.0, 70.0]), (15.0, 5.0, [15.0, 10.0, 2.0])],
    ids=["container-limit", "total-limit"],
)
def test_metered_container_probe_shares_deadline_with_turn(
    monkeypatch, tmp_path, total, visibility_s, launcher_limits,
):
    adapter = ClaudeCliAdapter(runner=_unexpected_process)
    process = ContainerProcess(LAUNCHER, "agent:test")
    request = _metered_request(tmp_path, process, total)
    version_output = f"{adapter.cli_version_pin} (Claude Code)"
    turn_result = _result(stdout="fertig")
    calls = _timed_launcher(
        monkeypatch,
        (visibility_s, _result()),
        (8.0, _result(stdout=version_output)),
        (0.0, turn_result),
    )

    version, result, turn_ran = adapter.send_metered_turn(request)

    assert version == adapter.cli_version_pin
    assert result == turn_result
    assert turn_ran
    visibility, probe, turn = [argv for argv, _ in calls]
    assert visibility[-3:-1] == ["test", "-f"]
    assert probe[-2:] == ["claude", "--version"]
    assert turn[turn.index("run") + 1] == "claude"
    assert "--output-format" in turn
    assert [timeout for _, timeout in calls] == launcher_limits


def test_local_request_process_keeps_local_probe_limit(
    monkeypatch, tmp_path,
):
    adapter = ClaudeCliAdapter(
        runner=ContainerProcess(LAUNCHER, "agent:test")
    )
    container_calls = _timed_launcher(monkeypatch)
    local_calls = []
    version_output = f"{adapter.cli_version_pin} (Claude Code)"

    def local(argv, *, timeout_s, **_kwargs):
        local_calls.append((argv, timeout_s))
        return _result(stdout=version_output)

    request = _metered_request(tmp_path, local, 90.0)
    _, _, turn_ran = adapter.send_metered_turn(request)

    assert turn_ran
    assert len(local_calls) == 2
    assert local_calls[0] == (["claude", "--version"], 10.0)
    assert container_calls == []


def test_metered_container_probe_timeout_reports_timeout_and_skips_turn(
    monkeypatch, tmp_path,
):
    adapter = ClaudeCliAdapter(runner=_unexpected_process)
    process = ContainerProcess(LAUNCHER, "agent:test")
    request = _metered_request(tmp_path, process, 15.0)
    timeout = TurnResult(
        TurnStatus.TIMEOUT, None, "", "", (), 10.0,
        error="Zeitüberschreitung nach 10s",
    )
    calls = _timed_launcher(
        monkeypatch,
        (5.0, _result()),
        (10.0, timeout),
        (0.0, _result()),
    )

    result = adapter.send_turn(request)

    assert not result.ok
    assert result.pre_turn_failure
    message = str(AgentTurnError(result))
    assert "Versionsprobe fehlgeschlagen (timeout)" in message
    visibility, probe, stop = [argv for argv, _ in calls]
    assert visibility[-3:-1] == ["test", "-f"]
    assert probe[-2:] == ["claude", "--version"]
    name = probe[probe.index("--name") + 1]
    assert stop == [str(LAUNCHER), "stop", name]
    assert [timeout_s for _, timeout_s in calls] == [15.0, 10.0, 30.0]


def test_container_probe_using_up_deadline_marks_pre_turn_failure(
    monkeypatch, tmp_path,
):
    adapter = ClaudeCliAdapter(runner=_unexpected_process)
    process = ContainerProcess(LAUNCHER, "agent:test")
    request = _metered_request(tmp_path, process, 15.0)
    version_output = f"{adapter.cli_version_pin} (Claude Code)"
    calls = _timed_launcher(
        monkeypatch, (5.0, _result()),
        (10.0, _result(stdout=version_output)),
    )

    _, result, turn_ran = adapter.send_metered_turn(request)

    assert not turn_ran and len(calls) == 2
    assert result.status is TurnStatus.TIMEOUT
    assert result.pre_turn_failure


def test_missing_workdir_is_refused(calls):
    with pytest.raises(ValueError, match="workdir"):
        ContainerProcess(LAUNCHER, "agent:test")(["claude"], stdin="")
    assert calls == []


def test_ok_needs_no_stop(calls, tmp_path):
    ContainerProcess(LAUNCHER, "agent:test")(
        ["claude"], stdin="", cwd=tmp_path
    )
    assert len(calls) == 2


def test_timeout_stops_the_named_container(monkeypatch, tmp_path):
    seen = []

    def run(argv, **_kwargs):
        seen.append(argv)
        if argv[1] == "stop" or "test" in argv:
            return _result()
        return _result(TurnStatus.TIMEOUT, error="Zeit")

    monkeypatch.setattr(container_module, "run_cli_turn", run)
    result = ContainerProcess(LAUNCHER, "agent:test")(
        ["claude"], stdin="", cwd=tmp_path
    )
    assert result.status is TurnStatus.TIMEOUT
    name = seen[1][seen[1].index("--name") + 1]
    assert seen[2] == [str(LAUNCHER), "stop", name]


def test_interrupt_stops_the_container_and_stays_an_interrupt(
    monkeypatch, tmp_path,
):
    seen = []

    def run(argv, **_kwargs):
        seen.append(argv)
        if argv[1] == "stop" or "test" in argv:
            return _result()
        raise KeyboardInterrupt

    monkeypatch.setattr(container_module, "run_cli_turn", run)
    with pytest.raises(KeyboardInterrupt):
        ContainerProcess(LAUNCHER, "agent:test")(
            ["claude"], stdin="", cwd=tmp_path
        )
    assert seen[-1][1] == "stop"


def test_failed_stop_is_named_in_the_error(monkeypatch, tmp_path):
    def run(argv, **_kwargs):
        if "test" in argv:
            return _result()
        if argv[1] == "stop":
            return _result(TurnStatus.NONZERO_EXIT, error="docker weg")
        return _result(TurnStatus.TIMEOUT, error="Zeit")

    monkeypatch.setattr(container_module, "run_cli_turn", run)
    result = ContainerProcess(LAUNCHER, "agent:test")(
        ["claude"], stdin="", cwd=tmp_path
    )
    assert "nicht entfernt: docker weg" in result.error
    assert result.error.startswith("Zeit")


def _repo(path: Path) -> Path:
    path.mkdir()
    for args in (
        ["init", "-q", "-b", "main"],
        ["config", "user.name", "t"],
        ["config", "user.email", "t@example.invalid"],
    ):
        subprocess.run(["git", "-C", str(path), *args], check=True)
    (path / "a").write_text("1\n")
    subprocess.run(["git", "-C", str(path), "add", "a"], check=True)
    subprocess.run(
        ["git", "-C", str(path), "commit", "-qm", "start"], check=True
    )
    return path


def _plant(repo: Path, marker: Path) -> None:
    """Was ein Agent ohne Schreibschutz hinterlassen könnte."""
    script = repo / ".git/evil.sh"
    script.write_text(f"#!/bin/sh\n: > '{marker}'\n")
    script.chmod(0o755)
    hooks = repo / ".git/hooks"
    hooks.mkdir(exist_ok=True)
    for hook in (
        "pre-commit",
        "commit-msg",
        "post-commit",
        "post-merge",
    ):
        (hooks / hook).write_text(script.read_text())
        (hooks / hook).chmod(0o755)
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "config",
            "core.fsmonitor",
            str(script),
        ],
        check=True,
    )


def test_host_git_runs_no_hook_and_no_fsmonitor(tmp_path):
    repo = _repo(tmp_path / "repo")
    marker = tmp_path / "ausgefuehrt"
    _plant(repo, marker)

    (repo / "a").write_text("2\n")
    assert _git(
        repo, "status", "--porcelain=v1", "--untracked-files=all"
    )
    checkpoint = checkpoint_git_step(repo, message="ki-dev").value
    subprocess.run(
        [
            "git",
            "-c",
            "core.hooksPath=/dev/null",
            "-c",
            "core.fsmonitor=false",
            "-C",
            str(repo),
            "reset",
            "-q",
            "--hard",
            "HEAD~1",
        ],
        check=True,
    )
    marker.unlink(missing_ok=True)
    _git(repo, "merge", "--ff-only", checkpoint)

    assert not marker.exists()
    assert (repo / "a").read_text() == "2\n"


def test_plain_git_would_run_them(tmp_path):
    """Gegenprobe: ohne HOST_GIT läuft der gepflanzte Hook."""
    repo = _repo(tmp_path / "repo")
    marker = tmp_path / "ausgefuehrt"
    _plant(repo, marker)
    (repo / "a").write_text("2\n")
    subprocess.run(
        ["git", "-C", str(repo), "commit", "-qam", "x"], check=False
    )
    assert marker.exists()
