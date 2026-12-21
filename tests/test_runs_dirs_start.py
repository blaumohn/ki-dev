"""start trägt --runs-dir in DATA/runs-dirs ein, vor dem Laufordner."""

import json
import sys
from pathlib import Path

import pytest

from ki_dev.flow.model import load_flow
from ki_dev.run_store import RunStore
from ki_dev.runner import cli
from ki_dev.runs_dirs import RUNS_DIRS
from tests.test_runner_cli_package import (
    invoke,
    profile,
    runner,
    writing_mock,
)
from tests.test_runner_cli_package import project as project
from tests.test_runtime_version import FIRST, make_version


def _start(tmp_path, *args):
    return runner.invoke(
        cli.commands(load_flow("implement"), tmp_path / "flow.toml"),
        ["start", "x-1", *args],
    )


def _list(data_home) -> Path:
    return data_home / "ki-dev" / RUNS_DIRS


def _without_version(monkeypatch, tmp_path):
    """Prozess ohne Runtime-Version: ``sys.prefix`` ohne Marker."""
    monkeypatch.setattr(sys, "prefix", str(tmp_path / "plain/venv"))


def _with_version(monkeypatch, data_home):
    """Prozess aus der Runtime-Version ``FIRST``."""
    root = make_version(data_home / "ki-dev", FIRST)
    monkeypatch.setattr(sys, "prefix", str(root / "venv"))


def test_relative_runs_dir_registered_resolved_once(
    tmp_path, project, monkeypatch, data_home
):
    _without_version(monkeypatch, tmp_path)
    writing_mock(monkeypatch)
    path = profile(tmp_path, project)
    for run_id in ("r1", "r2"):
        result = _start(tmp_path, "--profile", str(path),
                        "--run-id", run_id, "--runs-dir", "runs")
        assert result.exit_code == 0, result.output
        assert "nicht eingetragen" not in result.stderr
    assert _list(data_home).read_text() == (
        f"{(tmp_path / 'runs').resolve()}\n"
    )


@pytest.mark.parametrize("existing", [None, b"/alt"])
def test_start_without_runs_dir_leaves_list_alone(
    tmp_path, project, monkeypatch, data_home, existing
):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    if existing is not None:
        _list(data_home).parent.mkdir(parents=True)
        _list(data_home).write_bytes(existing)
    writing_mock(monkeypatch)
    path = profile(tmp_path, project)
    result = _start(tmp_path, "--profile", str(path))
    assert result.exit_code == 0, result.output
    if existing is None:
        assert not _list(data_home).exists()
    else:
        assert _list(data_home).read_bytes() == existing


def test_unwritable_list_exits_two_without_run_dir(
    tmp_path, project, monkeypatch, data_home
):
    _with_version(monkeypatch, data_home)
    _list(data_home).mkdir(parents=True)
    result = invoke(tmp_path, "start", "x-1", "--profile",
                    str(profile(tmp_path, project)))
    assert result.exit_code == 2, result.output
    assert f"{_list(data_home)}: nicht schreibbar" in " ".join(
        result.stderr.split()
    )
    assert not (tmp_path / "runs").exists()


def test_unwritable_list_without_version_starts_with_notice(
    tmp_path, project, monkeypatch, data_home
):
    _without_version(monkeypatch, tmp_path)
    _list(data_home).mkdir(parents=True)
    writing_mock(monkeypatch)
    result = invoke(tmp_path, "start", "x-1", "--profile",
                    str(profile(tmp_path, project)), "--run-id", "r1")
    assert result.exit_code == 0, result.output
    assert f"{_list(data_home)}: nicht schreibbar" in " ".join(
        result.stderr.split()
    )
    assert "Laufordner nicht eingetragen" in " ".join(
        result.stderr.split()
    )
    assert json.loads(result.stdout)["run_id"] == "r1"
    manifest = RunStore(tmp_path / "runs", "r1").load_manifest()
    assert manifest["runtime"] is None


def test_invalid_list_without_version_exits_two_without_run_dir(
    tmp_path, project, monkeypatch, data_home
):
    _without_version(monkeypatch, tmp_path)
    _list(data_home).parent.mkdir(parents=True)
    _list(data_home).write_bytes(b"relativ\n")
    result = invoke(tmp_path, "start", "x-1", "--profile",
                    str(profile(tmp_path, project)))
    assert result.exit_code == 2, result.output
    assert f"{_list(data_home)}:1: kein absoluter Pfad" in " ".join(
        result.stderr.split()
    )
    assert not (tmp_path / "runs").exists()


@pytest.mark.parametrize(
    ("environ", "message"),
    [
        ({}, "HOME fehlt"),
        ({"XDG_DATA_HOME": "relativ"}, "XDG_DATA_HOME muss"),
    ],
)
def test_undeterminable_data_exits_two_without_run_dir(
    tmp_path, project, monkeypatch, environ, message
):
    _without_version(monkeypatch, tmp_path)
    monkeypatch.delenv("XDG_DATA_HOME")
    monkeypatch.delenv("HOME", raising=False)
    for key, value in environ.items():
        monkeypatch.setenv(key, value)
    result = invoke(tmp_path, "start", "x-1", "--profile",
                    str(profile(tmp_path, project)))
    assert result.exit_code == 2, result.output
    assert message in result.stderr
    assert not (tmp_path / "runs").exists()


def test_help_of_start_names_list_and_resume_does_not(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("COLUMNS", "200")
    app = cli.commands(load_flow("implement"), tmp_path / "flow.toml")
    texts = {}
    for command in ("start", "resume"):
        result = runner.invoke(app, [command, "--help"])
        assert result.exit_code == 0, result.output
        texts[command] = " ".join(
            result.output.replace("│", " ").split()
        )
    assert "DATA/runs-dirs" in texts["start"]
    assert "~/.local/share/ki-dev" in texts["start"]
    assert "runs-dirs" not in texts["resume"].replace("--runs-dir", "")
