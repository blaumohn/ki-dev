"""Paketprüfung vor jeder Laufwirkung (ki-dev-ablauf-2bgu.17).

Echte Klassen, ``read_issue`` nicht gepatcht: ein Paket mit Ladefehler
endet bei jedem Befehl mit Exit 2 und „Ablauffehler:“, bevor Profil,
Bead, ``ignored_files``, Laufverzeichnis oder Arbeitsbaum berührt
werden."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from plumbum import local

from ki_dev.cli import main
from ki_dev.flow.model import FlowError, load_flow_file
from ki_dev.handoff.turn import bind_package
from tests.test_review_question_turns import (
    FLOW_DIR,
    PACKAGE_ERRORS,
    _profile,
    _workdir,
    _write_turn,
)

SECRET = "geheim.txt"


def _profile_with_ignored_file(tmp_path: Path, work: Path) -> Path:
    source = tmp_path / "quelle"
    source.mkdir()
    (source / SECRET).write_text("x\n", encoding="utf-8")
    exclude = work / ".git/info/exclude"
    with exclude.open("a", encoding="utf-8") as out:
        out.write(f"{SECRET}\n")
    path = _profile(tmp_path, work)
    with path.open("a", encoding="utf-8") as out:
        out.write(
            f'[ignored_files]\nsource = "{source}"\n'
            f'paths = ["{SECRET}"]\n'
        )
    return path


def _run(monkeypatch, capsys, path: Path, *args: str) -> list[str]:
    """``ki-dev -f`` mit Exit 2; liefert die Zeilen von stderr."""
    monkeypatch.setenv("KI_DEV_FLOW_PATH", str(path.parent))
    with pytest.raises(SystemExit) as raised:
        main(["-f", path.stem, *args])
    assert raised.value.code == 2
    err = capsys.readouterr().err
    return [re.sub(r"\s+", " ", line) for line in err.splitlines()]


def _message(lines: list[str]) -> str:
    return " ".join(lines)


def test_start_reports_package_error_before_any_write(
    tmp_path, monkeypatch, capsys
):
    path = _write_turn(tmp_path)
    work = _workdir(tmp_path)
    profile = _profile_with_ignored_file(tmp_path, work)
    runs = tmp_path / "runs"
    monkeypatch.chdir(tmp_path)

    lines = _run(
        monkeypatch, capsys, path, "start", "x-1",
        "--profile", str(profile), "--runs-dir", str(runs),
    )

    assert any(line.startswith("Ablauffehler:") for line in lines)
    assert "a.write: questions" in _message(lines)
    assert not runs.exists()
    assert not (work / SECRET).exists()
    with local.cwd(work):
        status = local["git"]["status", "--porcelain"].run(retcode=0)[1]
    assert status == ""


def test_package_error_wins_over_missing_profile(
    tmp_path, monkeypatch, capsys
):
    path = _write_turn(tmp_path)
    monkeypatch.chdir(tmp_path)

    lines = _run(
        monkeypatch, capsys, path, "start", "x-1",
        "--profile", str(tmp_path / "fehlt.toml"),
        "--runs-dir", str(tmp_path / "runs"),
    )

    message = _message(lines)
    assert any(line.startswith("Ablauffehler:") for line in lines)
    assert "a.write" in message
    assert "questions" in message
    assert "fehlt.toml" not in message


def test_status_of_a_broken_package_ends_with_exit_2(
    tmp_path, monkeypatch, capsys
):
    path = _write_turn(tmp_path)
    runs = tmp_path / "runs"
    runs.mkdir()
    monkeypatch.chdir(tmp_path)

    lines = _run(
        monkeypatch, capsys, path, "status", "irgendein-lauf",
        "--runs-dir", str(runs),
    )

    assert any(line.startswith("Ablauffehler:") for line in lines)


def test_bind_package_returns_a_schema_per_turn_state():
    flow = load_flow_file(FLOW_DIR / "implement.toml")

    ops = bind_package(flow)

    turns = [
        state.id for state in flow.states.values()
        if any(
            op.turn is not None and op.do not in flow.bindings
            for op in state.operations
        )
    ]
    assert turns
    for name in turns:
        assert name in ops.output_schemas


@pytest.mark.parametrize(("build", "parts"), PACKAGE_ERRORS)
def test_bind_package_raises_flow_error_for_broken_package(
    tmp_path, build, parts
):
    flow = load_flow_file(build(tmp_path))

    with pytest.raises(FlowError) as raised:
        bind_package(flow)

    for part in parts:
        assert part in str(raised.value)
