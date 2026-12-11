"""XDG-Basisordner: eine Regel für Laufdaten, Transkripte, Launcher."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from plumbum import local

from ki_dev.adapter.executors import container
from ki_dev.run_paths import runs_root
from ki_dev.xdg_paths import transcripts_dir

SRC = Path(__file__).resolve().parents[1] / "src"
LAUNCHER = "ki-dev/current/agent-container/scripts/agent-container"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    # Ohne Runtime-Marker gilt der Launcher unter XDG_DATA_HOME.
    monkeypatch.setattr(container, "read_runtime", lambda _: None)
    return tmp_path


@pytest.mark.parametrize("value", [None, "", "relativ"])
def test_unset_empty_and_relative_fall_back_to_home(
    home, monkeypatch, value
):
    for variable in ("XDG_DATA_HOME", "XDG_STATE_HOME"):
        if value is None:
            monkeypatch.delenv(variable, raising=False)
        else:
            monkeypatch.setenv(variable, value)
    share = home / ".local/share"
    assert transcripts_dir() == share / "ki-dev/transcripts"
    assert runs_root() == home / ".local/state/ki-dev/runs"
    assert container.default_launcher() == share / LAUNCHER


def test_absolute_values_are_used(home, monkeypatch):
    data, state = home / "daten", home / "zustand"
    monkeypatch.setenv("XDG_DATA_HOME", str(data))
    monkeypatch.setenv("XDG_STATE_HOME", str(state))
    assert transcripts_dir() == data / "ki-dev/transcripts"
    assert runs_root() == state / "ki-dev/runs"
    assert container.default_launcher() == data / LAUNCHER


def xdg_paths(tmp_path, *args, retcode=0):
    """Echter Prozess, wie scripts/agent-container ihn startet."""
    data = tmp_path / "daten"
    with local.env(
        HOME=str(tmp_path), XDG_DATA_HOME=str(data), PYTHONPATH=str(SRC)
    ):
        return local[sys.executable].run(
            ["-m", "ki_dev.xdg_paths", *args],
            retcode=retcode,
            timeout=30,
        )


def test_module_prints_transcripts_dir(tmp_path):
    _, stdout, _ = xdg_paths(tmp_path)
    assert stdout == f"{tmp_path / 'daten/ki-dev/transcripts'}\n"


def test_module_rejects_extra_arguments(tmp_path):
    _, stdout, stderr = xdg_paths(tmp_path, "weiter", retcode=2)
    assert stdout == ""
    assert "unrecognized arguments" in stderr
