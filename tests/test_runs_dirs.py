"""Liste der Laufordner: Leser, Eintrag und gleichzeitige Einträge."""

import subprocess
import sys
from pathlib import Path

import pytest

from ki_dev.runs_dirs import (
    RUNS_DIRS,
    RunsDirsError,
    RunsDirsUnwritableError,
    parse_runs_dirs,
    read_runs_dirs,
    register,
    register_start,
)


def _environ(tmp_path):
    return {"XDG_DATA_HOME": str(tmp_path)}


def _data(tmp_path):
    return tmp_path / "ki-dev"


def test_missing_list_is_none_and_empty_list_is_empty(tmp_path):
    assert read_runs_dirs(tmp_path) is None
    (tmp_path / RUNS_DIRS).write_bytes(b"")
    assert read_runs_dirs(tmp_path) == []


def test_blank_lines_skipped_and_duplicates_once_in_first_order():
    raw = b"/b\n\n  \n/a\n/b\n/a/\n"
    assert parse_runs_dirs(raw, "liste") == [Path("/b"), Path("/a")]


def test_read_parses_file(tmp_path):
    (tmp_path / RUNS_DIRS).write_bytes(b"/x\n\n/y\n/x\n")
    assert read_runs_dirs(tmp_path) == [Path("/x"), Path("/y")]


def test_relative_path_names_list_and_line_without_raw_value(tmp_path):
    path = tmp_path / RUNS_DIRS
    path.write_bytes(b"/ok\n\ngeheim/relativ\n")
    with pytest.raises(RunsDirsError) as caught:
        read_runs_dirs(tmp_path)
    assert str(caught.value) == f"{path}:3: kein absoluter Pfad"
    assert "geheim" not in str(caught.value)


def test_register_rejects_list_with_relative_path(tmp_path):
    data = _data(tmp_path)
    data.mkdir()
    path = data / RUNS_DIRS
    path.write_bytes(b"geheim\n")
    with pytest.raises(RunsDirsError) as caught:
        register(_environ(tmp_path), tmp_path / "runs")
    assert str(caught.value) == f"{path}:1: kein absoluter Pfad"
    assert path.read_bytes() == b"geheim\n"


def test_invalid_utf8_names_encoding_without_raw_value(tmp_path):
    with pytest.raises(RunsDirsError) as caught:
        parse_runs_dirs(b"/geheim\xff\n", "liste")
    message = str(caught.value)
    assert message.startswith("liste: ungültige Kodierung")
    assert "UTF-8" in message
    assert "geheim" not in message


def test_register_rejects_invalid_utf8(tmp_path):
    data = _data(tmp_path)
    data.mkdir()
    (data / RUNS_DIRS).write_bytes(b"/a\xff\n")
    with pytest.raises(RunsDirsError, match="ungültige Kodierung"):
        register(_environ(tmp_path), tmp_path / "runs")


@pytest.mark.parametrize("broken", ["list_is_dir", "data_is_file"])
def test_read_other_os_error_names_list(tmp_path, broken):
    data = tmp_path / "data"
    if broken == "list_is_dir":
        (data / RUNS_DIRS).mkdir(parents=True)
    else:
        data.write_text("")
    with pytest.raises(RunsDirsError) as caught:
        read_runs_dirs(data)
    assert str(data / RUNS_DIRS) in str(caught.value)


def test_register_creates_data_and_writes_resolved_path(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    path = register(_environ(tmp_path / "xdg"), Path("runs"))
    assert path == tmp_path / "xdg/ki-dev" / RUNS_DIRS
    assert path.read_text() == f"{tmp_path / 'runs'}\n"


def test_register_twice_keeps_one_line(tmp_path):
    register(_environ(tmp_path), tmp_path / "runs")
    path = register(_environ(tmp_path), tmp_path / "runs/../runs")
    assert path.read_text() == f"{tmp_path / 'runs'}\n"


def test_register_appends_after_line_without_newline(tmp_path):
    data = _data(tmp_path)
    data.mkdir()
    (data / RUNS_DIRS).write_bytes(b"/alt")
    path = register(_environ(tmp_path), tmp_path / "runs")
    assert path.read_text() == f"/alt\n{tmp_path / 'runs'}\n"
    assert read_runs_dirs(data) == [Path("/alt"), tmp_path / "runs"]


@pytest.mark.parametrize("broken", ["list_is_dir", "data_is_file"])
def test_register_not_writable_names_list(tmp_path, broken):
    data = _data(tmp_path)
    if broken == "list_is_dir":
        (data / RUNS_DIRS).mkdir(parents=True)
    else:
        data.write_text("")
    with pytest.raises(RunsDirsError) as caught:
        register(_environ(tmp_path), tmp_path / "runs")
    assert str(caught.value) == f"{data / RUNS_DIRS}: nicht schreibbar"


@pytest.mark.parametrize(
    ("environ", "message"),
    [
        ({}, "HOME fehlt"),
        ({"XDG_DATA_HOME": "relativ"}, "XDG_DATA_HOME muss"),
    ],
)
def test_register_without_data_dir_raises(tmp_path, environ, message):
    with pytest.raises(RunsDirsError, match=message):
        register(environ, tmp_path / "runs")


def test_register_start_with_version_raises_unwritable(tmp_path):
    (_data(tmp_path) / RUNS_DIRS).mkdir(parents=True)
    with pytest.raises(RunsDirsUnwritableError):
        register_start(_environ(tmp_path), tmp_path / "runs", "v1")


def test_register_start_without_version_returns_notice(tmp_path):
    (_data(tmp_path) / RUNS_DIRS).mkdir(parents=True)
    notice = register_start(_environ(tmp_path), tmp_path / "runs", None)
    assert notice == (
        f"Hinweis: {_data(tmp_path) / RUNS_DIRS}: nicht schreibbar; "
        "Laufordner nicht eingetragen (Lauf ohne Runtime-Version)"
    )


def test_register_start_writable_registers_without_notice(tmp_path):
    runs = tmp_path / "runs"
    assert register_start(_environ(tmp_path), runs, None) is None
    assert read_runs_dirs(_data(tmp_path)) == [runs]


def test_register_start_invalid_list_without_version_raises(tmp_path):
    data = _data(tmp_path)
    data.mkdir()
    (data / RUNS_DIRS).write_bytes(b"relativ\n")
    with pytest.raises(RunsDirsError, match="kein absoluter") as caught:
        register_start(_environ(tmp_path), tmp_path / "runs", None)
    assert not isinstance(caught.value, RunsDirsUnwritableError)


def test_register_start_without_data_dir_raises(tmp_path):
    with pytest.raises(RunsDirsError, match="HOME fehlt"):
        register_start({}, tmp_path / "runs", None)


_REGISTER = """
import sys
from pathlib import Path
from ki_dev.runs_dirs import register
start = Path(sys.argv[2])
while not start.exists():
    pass
register({"XDG_DATA_HOME": sys.argv[1]}, Path(sys.argv[3]))
"""


def test_concurrent_processes_write_one_line(tmp_path):
    start = tmp_path / "go"
    runs = tmp_path / "runs"
    processes = [
        subprocess.Popen(
            [sys.executable, "-c", _REGISTER, str(tmp_path), str(start),
             str(runs)],
        )
        for _ in range(4)
    ]
    try:
        start.touch()
        codes = [process.wait(timeout=60) for process in processes]
    finally:
        for process in processes:
            process.kill()
    assert codes == [0, 0, 0, 0]
    assert (_data(tmp_path) / RUNS_DIRS).read_text() == f"{runs}\n"
