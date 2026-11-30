"""Runtime-Versionen anzeigen und umschalten: list, use, Make-Ziele."""

import json
import shlex
import shutil
import sys
from pathlib import Path

import pytest
from plumbum import local

from ki_dev.runtime_version import ID_PATTERN, activate, main
from tests.test_runtime_version import FIRST, SECOND, make_version

ROOT = Path(__file__).resolve().parents[1]
HINT = "Keine Runtime-Version; make setup-runtime baut eine."


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    return tmp_path / "ki-dev"


def current_target(data):
    current = data / "current"
    return current.readlink() if current.is_symlink() else None


def test_list_sorted_with_active_mark(data, capsys):
    make_version(data, SECOND)
    activate(make_version(data, FIRST))
    capsys.readouterr()
    assert main(["list"]) == 0
    out = capsys.readouterr().out
    assert out == f"* {FIRST}\n  {SECOND}\n"


def test_list_without_current_marks_nothing(data, capsys):
    make_version(data, FIRST)
    assert main(["list"]) == 0
    assert capsys.readouterr().out == f"  {FIRST}\n"


def test_list_skips_folder_without_marker(data, capsys):
    make_version(data, FIRST)
    (data / "versions" / SECOND / "venv").mkdir(parents=True)
    (data / "versions" / "datei").touch()
    assert main(["list"]) == 0
    assert capsys.readouterr().out == f"  {FIRST}\n"


@pytest.mark.parametrize("versions", [False, True])
def test_list_without_finished_version_prints_hint(
    data, capsys, versions
):
    if versions:
        (data / "versions" / FIRST / "venv").mkdir(parents=True)
    assert main(["list"]) == 0
    captured = capsys.readouterr()
    assert captured.out == f"{HINT}\n"
    assert captured.err == ""


def test_list_reports_invalid_marker_and_keeps_valid(data, capsys):
    make_version(data, FIRST)
    broken = make_version(data, SECOND)
    marker = broken / "runtime.json"
    values = json.loads(marker.read_text()) | {"dirty": "geheim"}
    marker.write_text(json.dumps(values))
    assert main(["list"]) == 2
    captured = capsys.readouterr()
    assert captured.out == f"  {FIRST}\n"
    assert captured.err == (
        f"runtime_version: {SECOND}: runtime.json: dirty\n"
    )
    assert "geheim" not in captured.err + captured.out


def test_use_switches_and_prints_fallback(data, capsys):
    first = make_version(data, FIRST)
    make_version(data, SECOND)
    assert main(["use", FIRST]) == 0
    assert capsys.readouterr().out == f"Aktiv: {FIRST}\n"
    assert main(["use", SECOND]) == 0
    assert current_target(data) == Path(f"versions/{SECOND}")
    assert capsys.readouterr().out.splitlines() == [
        f"Aktiv: {SECOND}",
        f"Rückfall: {first}/venv/bin/python -I -m "
        f"ki_dev.runtime_version activate {first}",
    ]


@pytest.mark.parametrize(
    "version_id", [f"../{FIRST}", f"{FIRST}/venv", "", f"{FIRST}\n"]
)
def test_use_rejects_id_against_pattern(data, capsys, version_id):
    activate(make_version(data, FIRST))
    make_version(data, SECOND)
    capsys.readouterr()
    assert main(["use", version_id]) == 2
    error = capsys.readouterr().err
    assert error == (
        "runtime_version: Kennung entspricht nicht dem Muster\n"
    )
    assert current_target(data) == Path(f"versions/{FIRST}")


def test_use_unknown_version(data, capsys):
    activate(make_version(data, FIRST))
    capsys.readouterr()
    assert main(["use", SECOND]) == 2
    assert "unbekannte Version" in capsys.readouterr().err
    assert current_target(data) == Path(f"versions/{FIRST}")


def test_use_refuses_folder_without_marker(data, capsys):
    activate(make_version(data, FIRST))
    (data / "versions" / SECOND / "venv").mkdir(parents=True)
    capsys.readouterr()
    assert main(["use", SECOND]) == 2
    assert "runtime.json fehlt" in capsys.readouterr().err
    assert current_target(data) == Path(f"versions/{FIRST}")


@pytest.fixture
def no_home_lookup(monkeypatch):
    """Belegt, dass weder Path.home noch passwd befragt wird."""
    def fail(*_args):
        raise AssertionError("Path.home befragt")
    monkeypatch.setattr(Path, "home", fail)
    monkeypatch.setattr(Path, "expanduser", fail)


@pytest.mark.parametrize("command", [["list"], ["use", FIRST]])
def test_relative_xdg_data_home_is_error(
    tmp_path, monkeypatch, capsys, no_home_lookup, command
):
    home = tmp_path / "home"
    data = home / ".local/share/ki-dev"
    activate(make_version(data, FIRST))
    make_version(data, SECOND)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_DATA_HOME", "relativ")
    capsys.readouterr()
    assert main(command) == 2
    assert capsys.readouterr().err == (
        "runtime_version: XDG_DATA_HOME muss ein absoluter Pfad sein\n"
    )
    assert not (tmp_path / "relativ").exists()
    assert current_target(data) == Path(f"versions/{FIRST}")


@pytest.mark.parametrize("xdg", [None, ""])
@pytest.mark.parametrize("command", [["list"], ["use", FIRST]])
def test_missing_home_is_error(
    tmp_path, monkeypatch, capsys, no_home_lookup, xdg, command
):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("HOME", raising=False)
    if xdg is None:
        monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    else:
        monkeypatch.setenv("XDG_DATA_HOME", xdg)
    assert main(command) == 2
    assert capsys.readouterr().err == "runtime_version: HOME fehlt\n"
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("xdg", [None, ""])
@pytest.mark.parametrize("command", [["list"], ["use", FIRST]])
def test_relative_home_is_error(
    tmp_path, monkeypatch, capsys, no_home_lookup, xdg, command
):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", "relativ")
    if xdg is None:
        monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    else:
        monkeypatch.setenv("XDG_DATA_HOME", xdg)
    assert main(command) == 2
    assert capsys.readouterr().err == (
        "runtime_version: HOME muss ein absoluter Pfad sein\n"
    )
    assert list(tmp_path.iterdir()) == []


# Echte Make-Ziele an einer Makefile-Kopie: Das Wrapper-Python startet
# das Python dieser Tests mit src aus dem Checkout und hinterlässt eine
# Spur; so wird weder das echte .venv gebaut noch eine Installation
# berührt.


@pytest.fixture
def make_copy(tmp_path):
    repo = tmp_path / "repo"
    bin_dir = repo / ".venv/bin"
    bin_dir.mkdir(parents=True)
    shutil.copy(ROOT / "Makefile", repo / "Makefile")
    (bin_dir / "ki-dev").touch()
    trace = tmp_path / "python-gestartet"
    wrapper = bin_dir / "python"
    wrapper.write_text(
        "#!/bin/sh\n"
        f": > {shlex.quote(str(trace))}\n"
        f"PYTHONPATH={shlex.quote(str(ROOT / 'src'))} "
        f"exec {shlex.quote(sys.executable)} \"$@\"\n"
    )
    wrapper.chmod(0o755)
    return repo, trace


def run_make(repo, home, *args):
    """make an der Kopie, ohne VERSION und Make-Steuerung von außen."""
    with local.env(XDG_DATA_HOME=str(home), HOME=str(home)):
        for name in ("VERSION", "MAKEFLAGS", "MAKELEVEL", "MFLAGS"):
            local.env.pop(name, None)
        return local["make"].run(
            args=["-C", str(repo), *args],
            cwd=str(repo),
            retcode=None,
            timeout=30,
        )


def test_make_runtime_list_without_current_python(make_copy, tmp_path):
    repo, trace = make_copy
    data = tmp_path / "ki-dev"
    activate(make_version(data, FIRST))
    make_version(data, SECOND)
    assert not (data / "current/venv/bin/python").exists()
    code, out, _ = run_make(repo, tmp_path, "-s", "runtime-list")
    assert code == 0
    assert out == f"* {FIRST}\n  {SECOND}\n"
    assert trace.exists()


def test_make_runtime_use_switches(make_copy, tmp_path):
    repo, _ = make_copy
    data = tmp_path / "ki-dev"
    activate(make_version(data, FIRST))
    make_version(data, SECOND)
    code, out, _ = run_make(
        repo, tmp_path, "-s", "runtime-use", f"VERSION={SECOND}"
    )
    assert code == 0
    assert out.splitlines()[0] == f"Aktiv: {SECOND}"
    assert current_target(data) == Path(f"versions/{SECOND}")


def test_make_runtime_use_without_version_stops_early(
    make_copy, tmp_path
):
    repo, trace = make_copy
    data = tmp_path / "ki-dev"
    activate(make_version(data, FIRST))
    make_version(data, SECOND)
    code, _, error = run_make(repo, tmp_path, "runtime-use")
    assert code != 0
    assert "runtime-use braucht VERSION=ID" in error
    assert not trace.exists()
    assert current_target(data) == Path(f"versions/{FIRST}")


def test_make_help_names_runtime_targets(make_copy, tmp_path):
    repo, _ = make_copy
    code, out, _ = run_make(repo, tmp_path, "-s", "help")
    assert code == 0
    assert "make runtime-list" in out
    assert "make runtime-use VERSION=ID" in out


def test_makefile_has_no_own_id_pattern():
    text = (ROOT / "Makefile").read_text()
    assert "ID_PATTERN" not in text
    assert ID_PATTERN not in text
    assert "[0-9]{8}" not in text
    comment = text[:text.index("setup-runtime:\n")]
    comment = comment[comment.rindex("\n\n"):]
    assert "make runtime-list" in comment
    assert "make runtime-use VERSION=ID" in comment
