"""Marker, Umschalten und Launcherwahl der Runtime-Versionen."""

import json
import sys
from pathlib import Path

import pytest
from plumbum import local

from ki_dev.adapter.executors import ContainerProcess, default_launcher
from ki_dev.runner.container import container_process
from ki_dev.runtime_version import (
    ID_PATTERN,
    RuntimeVersionError,
    activate,
    main,
    read_runtime,
    write_marker,
)

pytestmark = pytest.mark.usefixtures("image_present")

ROOT = Path(__file__).resolve().parents[1]
FIRST = "20261128T120000000000Z-abcdef012345"
SECOND = "20261128T120000000001Z-abcdef012345-dirty"


def make_version(data, version_id):
    """Fertige Version mit Launcher und Marker, ohne echten venv."""
    root = data / "versions" / version_id
    (root / "venv").mkdir(parents=True)
    launcher = root / "agent-container/scripts/agent-container"
    launcher.parent.mkdir(parents=True)
    launcher.touch()
    write_marker(root, "abcdef012345", version_id.endswith("-dirty"))
    return root


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setattr(sys, "prefix", str(tmp_path / "plain/venv"))
    return tmp_path / "ki-dev"


def test_read_runtime(data):
    root = make_version(data, FIRST)
    runtime = read_runtime(root / "venv")
    assert runtime.id == FIRST
    assert runtime.launcher == (
        root / "agent-container/scripts/agent-container"
    )
    assert json.loads((root / "runtime.json").read_text()) == {
        "id": FIRST, "commit": "abcdef012345", "dirty": False,
    }
    assert read_runtime(data / "plain/venv") is None


@pytest.mark.parametrize(("change", "field"), [
    ({"dirty": "geheim"}, "dirty"),
    ({"id": SECOND}, "id"),
    ({"extra": 1}, "extra"),
    ({"commit": None}, "commit"),
])
def test_invalid_marker_names_field_not_current(
    data, monkeypatch, change, field
):
    current = make_version(data, SECOND)
    (data / "current").symlink_to(f"versions/{SECOND}")
    root = make_version(data, FIRST)
    marker = root / "runtime.json"
    values = json.loads(marker.read_text()) | change
    marker.write_text(json.dumps(values))
    monkeypatch.setattr(sys, "prefix", str(root / "venv"))
    with pytest.raises(RuntimeVersionError) as caught:
        default_launcher()
    assert str(caught.value) == f"runtime.json: {field}"
    with pytest.raises(ValueError) as caught:
        container_process({}, "x:1")
    expected = f"container.launcher: runtime.json: {field}"
    assert str(caught.value) == expected
    assert "geheim" not in str(caught.value)
    assert str(current) not in str(caught.value)


def test_missing_required_field_is_named(data):
    root = make_version(data, FIRST)
    (root / "runtime.json").write_text(json.dumps({"id": FIRST}))
    pattern = "^runtime.json: commit$"
    with pytest.raises(RuntimeVersionError, match=pattern):
        read_runtime(root / "venv")


def test_write_rejects_invalid_commit(tmp_path):
    root = tmp_path / "versions" / FIRST
    root.mkdir(parents=True)
    code, _, error = local[sys.executable].run(
        args=[
            "-m", "ki_dev.runtime_version", "write", str(root),
            "--commit", "XYZ",
        ],
        retcode=None,
        timeout=30,
    )
    assert code == 2
    assert "runtime.json: commit" in error
    assert "XYZ" not in error
    assert list(root.iterdir()) == []


def test_activate_and_fallback_line(data):
    first = make_version(data, FIRST)
    second = make_version(data, SECOND)
    assert activate(first) == [f"Aktiv: {FIRST}"]
    assert (data / "current").readlink() == Path(f"versions/{FIRST}")
    lines = activate(second)
    assert (data / "current").readlink() == Path(f"versions/{SECOND}")
    assert lines == [
        f"Aktiv: {SECOND}",
        f"Rückfall: {first}/venv/bin/python -I -m "
        f"ki_dev.runtime_version activate {first}",
    ]
    assert activate(second) == [f"Aktiv: {SECOND}"]
    assert sorted(path.name for path in data.iterdir()) == [
        "current", "versions",
    ]


def test_activate_refuses_unfinished_or_foreign_folder(data, capsys):
    first = make_version(data, FIRST)
    activate(first)
    unfinished = data / "versions" / SECOND
    (unfinished / "venv").mkdir(parents=True)
    assert main(["activate", str(unfinished)]) == 2
    assert "runtime.json fehlt" in capsys.readouterr().err
    foreign = data / "elsewhere" / FIRST
    foreign.mkdir(parents=True)
    assert main(["activate", str(foreign)]) == 2
    assert (data / "current").readlink() == Path(f"versions/{FIRST}")


def test_process_of_a_version_keeps_its_own_launcher(data, monkeypatch):
    first = make_version(data, FIRST)
    activate(make_version(data, SECOND))
    monkeypatch.setattr(sys, "prefix", str(first / "venv"))
    assert container_process({}, "x:1") == ContainerProcess(
        first / "agent-container/scripts/agent-container", "x:1"
    )


def test_start_through_current_uses_active_version(data, monkeypatch):
    first = make_version(data, FIRST)
    activate(first)
    monkeypatch.setattr(sys, "prefix", str(data / "current/venv"))
    assert default_launcher() == (
        first.resolve() / "agent-container/scripts/agent-container"
    )


def test_launcher_without_marker_survives_switch(data):
    first = make_version(data, FIRST)
    activate(first)
    process = container_process({}, "x:1")
    activate(make_version(data, SECOND))
    launcher = (
        first.resolve() / "agent-container/scripts/agent-container"
    )
    assert process.launcher == launcher
    assert process.launcher.resolve() == launcher


def test_missing_current_reports_missing_launcher(data):
    with pytest.raises(ValueError, match="make setup-runtime"):
        container_process({}, "x:1")


def test_setup_script_has_no_own_id_pattern():
    script = (ROOT / "scripts/setup-runtime.sh").read_text()
    assert ID_PATTERN not in script
    assert "[0-9" not in script
    assert "{12}" not in script
    assert "ki_dev.runtime_version write" in script
