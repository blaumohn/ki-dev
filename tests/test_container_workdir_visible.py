"""Sichtbarkeit und Probe-Fehler ohne Docker oder Agentenverbrauch."""

from dataclasses import replace
from pathlib import Path

import pytest

from ki_dev.adapter.executors import ClaudeCliAdapter, ContainerProcess
from ki_dev.adapter.executors import container as container_module
from ki_dev.adapter.executors.contract import (
    Effort,
    TurnRequest,
    TurnStatus,
)
from tests.test_container_process import LAUNCHER, _result


def request(path):
    return TurnRequest(
        session_id="s", message="Auftrag", model="sonnet",
        effort=Effort.MEDIUM, workdir=path, env={},
    )


@pytest.mark.parametrize("exit_code", [1, 125])
def test_invisible_workdir_blocks_probe_and_turn(
    tmp_path, monkeypatch, exit_code
):
    calls = []

    def run(argv, **kwargs):
        calls.append(argv)
        if argv[1] == "stop":
            return _result()
        assert argv[argv.index("run") + 1:][:2] == ["test", "-f"]
        assert Path(argv[-1]).is_file()
        return replace(
            _result(TurnStatus.NONZERO_EXIT), exit_code=exit_code,
            stderr=("Worktree ist im Container nicht nutzbar"
                    if exit_code == 125 else ""),
        )

    monkeypatch.setattr(container_module, "run_cli_turn", run)
    process = ContainerProcess(LAUNCHER, "agent:test")
    adapter = ClaudeCliAdapter(runner=process)
    for _ in range(2):
        version, result, started = adapter.send_metered_turn(
            request(tmp_path)
        )
        assert result.status is TurnStatus.START_ERROR
        assert "im Container nicht sichtbar" in result.error
        assert str(tmp_path) in result.error
        assert version is None
        assert not started
    assert len(calls) == 2  # Markerprüfung und Stop, kein Agent.
    assert not list(tmp_path.glob(".ki-dev-visible-*"))


def test_visible_workdir_is_checked_once_per_path_and_process(
    tmp_path, monkeypatch
):
    calls = []
    adapter = ClaudeCliAdapter()

    def run(argv, **kwargs):
        command = argv[argv.index("run") + 1:]
        calls.append(command)
        if command[0] == "test":
            assert Path(command[-1]).is_file()
        return _result(
            stdout=f"{adapter.cli_version_pin} (Claude Code)"
        )

    monkeypatch.setattr(container_module, "run_cli_turn", run)
    process = ContainerProcess(LAUNCHER, "agent:test")
    adapter = ClaudeCliAdapter(runner=process)
    other = tmp_path / "other"
    other.mkdir()
    for path in (tmp_path, tmp_path / ".", other):
        _, result, started = adapter.send_metered_turn(request(path))
        assert result.status is TurnStatus.OK
        assert started
    assert [call[0] for call in calls].count("test") == 2
    assert calls[1] == ["claude", "--version"]
    assert calls[3] == ["claude", "--version"]
    assert not list(tmp_path.rglob(".ki-dev-visible-*"))
    ContainerProcess(LAUNCHER, "agent:test")(
        ["true"], stdin="", cwd=tmp_path
    )
    assert [call[0] for call in calls].count("test") == 3


@pytest.mark.parametrize("container", [False, True])
def test_failed_version_probe_reports_exit_and_first_stderr_line(
    tmp_path, monkeypatch, container
):
    calls = []

    def run(argv, **kwargs):
        if container and argv[1] == "stop":
            return _result()
        command = argv[argv.index("run") + 1:] if container else argv
        calls.append(command)
        if command[0] == "test":
            return _result()
        assert command == ["claude", "--version"]
        return replace(
            _result(TurnStatus.NONZERO_EXIT, error="Exitstatus 42"),
            exit_code=42, stderr="Probe kaputt\nWeitere Details",
        )

    monkeypatch.setattr(container_module, "run_cli_turn", run)
    runner = (
        ContainerProcess(LAUNCHER, "agent:test") if container else run
    )
    adapter = ClaudeCliAdapter(runner=runner)
    version, result, started = adapter.send_metered_turn(
        request(tmp_path)
    )
    assert version is None
    assert not started
    assert result.status is TurnStatus.START_ERROR
    assert "Exitcode 42" in result.error
    assert "Probe kaputt" in result.error
    assert "Weitere Details" not in result.error
    assert "unbekannt" not in result.error
    assert len(calls) == (2 if container else 1)


@pytest.mark.parametrize(("status", "exit_code"), [
    (TurnStatus.TIMEOUT, None),
    (TurnStatus.START_ERROR, None),
    (TurnStatus.NONZERO_EXIT, 125),
    (TurnStatus.NONZERO_EXIT, 1),
])
def test_visibility_process_errors_stay_distinct(
    tmp_path, monkeypatch, status, exit_code
):
    def run(argv, **kwargs):
        if argv[1] == "stop":
            return _result()
        return replace(
            _result(status, error="Docker nicht erreichbar"),
            exit_code=exit_code, stderr="Docker nicht erreichbar",
        )

    monkeypatch.setattr(container_module, "run_cli_turn", run)
    result = ContainerProcess(LAUNCHER, "agent:test")(
        ["claude"], stdin="", cwd=tmp_path
    )
    assert result.status is status
    assert "Docker nicht erreichbar" in result.error
    assert "nicht sichtbar" not in result.error
    assert not list(tmp_path.glob(".ki-dev-visible-*"))


@pytest.mark.parametrize("timeout_s", [1, 5])
def test_visibility_check_shares_the_process_deadline(
    tmp_path, monkeypatch, timeout_s
):
    calls = []
    clock = iter([100.0, 102.0])
    monkeypatch.setattr(container_module.time, "monotonic",
                        lambda: next(clock))

    def run(argv, **kwargs):
        calls.append((argv, kwargs))
        return _result()

    monkeypatch.setattr(container_module, "run_cli_turn", run)
    result = ContainerProcess(LAUNCHER, "agent:test")(
        ["true"], stdin="", cwd=tmp_path, timeout_s=timeout_s
    )
    assert calls[0][1]["timeout_s"] == timeout_s
    if timeout_s == 1:
        assert result.status is TurnStatus.TIMEOUT
        assert len(calls) == 1
    else:
        assert result.status is TurnStatus.OK
        assert calls[1][1]["timeout_s"] == 3


def test_marker_is_removed_on_interrupt(tmp_path, monkeypatch):
    def run(argv, **kwargs):
        if argv[1] == "stop":
            return _result()
        raise KeyboardInterrupt

    monkeypatch.setattr(container_module, "run_cli_turn", run)
    with pytest.raises(KeyboardInterrupt):
        ContainerProcess(LAUNCHER, "agent:test")(
            ["true"], stdin="", cwd=tmp_path
        )
    assert not list(tmp_path.glob(".ki-dev-visible-*"))


def test_missing_host_workdir_does_not_start_container(
    tmp_path, monkeypatch
):
    def forbidden(*args, **kwargs):
        pytest.fail("Ohne Host-Ordner darf kein Container starten")

    monkeypatch.setattr(container_module, "run_cli_turn", forbidden)
    result = ContainerProcess(LAUNCHER, "agent:test")(
        ["true"], stdin="", cwd=tmp_path / "missing"
    )
    assert result.status is TurnStatus.START_ERROR
    assert "Sichtbarkeitsprüfung" in result.error
