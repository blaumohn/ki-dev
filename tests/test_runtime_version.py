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
    RUN_RUNTIME_SCHEMA,
    Runtime,
    RuntimeVersionError,
    activate,
    main,
    process_runtime,
    read_runtime,
    recorded_runtime,
    run_runtime_field,
    write_marker,
)
from tests.usage_runner_helpers import (
    connect_runner,
    start_profile,
    usage_store,
    write_profile,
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
    # Kein temporärer Verweis bleibt; versions.lock: Umschaltsperre.
    assert sorted(path.name for path in data.iterdir()) == [
        "current", "versions", "versions.lock",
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


def test_start_records_runtime_of_process(data, tmp_path, monkeypatch):
    root = make_version(data, FIRST)
    monkeypatch.setattr(sys, "prefix", str(root / "venv"))
    connect_runner(monkeypatch)
    start_profile(tmp_path, write_profile(tmp_path))
    manifest = usage_store(tmp_path).load_manifest()
    assert manifest["runtime"] == {"id": FIRST}
    assert "runtime" not in usage_store(tmp_path).load_record()["data"]


def test_start_without_marker_records_null(data, tmp_path, monkeypatch):
    (tmp_path / "plain/venv").mkdir(parents=True)
    connect_runner(monkeypatch)
    start_profile(tmp_path, write_profile(tmp_path))
    assert usage_store(tmp_path).load_manifest()["runtime"] is None


def test_start_with_invalid_marker_aborts_before_run_folder(
    data, tmp_path, monkeypatch
):
    root = make_version(data, FIRST)
    marker = root / "runtime.json"
    marker.write_text(json.dumps({
        **json.loads(marker.read_text()), "id": "geheim",
    }))
    monkeypatch.setattr(sys, "prefix", str(root / "venv"))
    connect_runner(monkeypatch)
    with pytest.raises(ValueError) as caught:
        start_profile(tmp_path, write_profile(tmp_path))
    assert str(caught.value) == "runtime: runtime.json: id"
    assert not (tmp_path / "runs/run-a").exists()


def test_process_runtime_over_current_names_version(data):
    activate(make_version(data, FIRST))
    runtime = process_runtime(str(data / "current/venv"))
    assert runtime.id == FIRST


def test_process_runtime_keeps_invalid_marker_error(data):
    root = make_version(data, FIRST)
    (root / "runtime.json").write_text("{")
    with pytest.raises(RuntimeVersionError, match="kein JSON"):
        process_runtime(str(root / "venv"))


def test_run_runtime_field(tmp_path):
    runtime = Runtime(FIRST, tmp_path / "versions" / FIRST)
    assert run_runtime_field(runtime) == {"id": FIRST}
    assert run_runtime_field(None) is None


def test_run_runtime_schema_uses_id_pattern():
    schema = RUN_RUNTIME_SCHEMA.schema
    assert schema["properties"]["id"]["pattern"] is ID_PATTERN
    assert RUN_RUNTIME_SCHEMA.is_valid(None)


def test_run_runtime_schema_rejects_other_id_with_path():
    errors = list(RUN_RUNTIME_SCHEMA.iter_errors({"id": "geheim"}))
    assert [list(error.absolute_path) for error in errors] == [["id"]]
    with pytest.raises(RuntimeVersionError) as caught:
        run_runtime_field(Runtime("geheim", Path("versions/geheim")))
    assert str(caught.value) == "manifest.json: runtime.id"
    assert "geheim" not in str(caught.value)


def test_recorded_runtime_reads_id():
    assert recorded_runtime({"runtime": {"id": FIRST}}) == FIRST


def test_recorded_runtime_null_is_without_version():
    assert recorded_runtime({"runtime": None}) is None


def test_recorded_runtime_missing_field_is_without_version():
    assert recorded_runtime({"started": "x"}) is None


def test_recorded_runtime_reads_field_written_by_start(tmp_path):
    runtime = Runtime(FIRST, tmp_path / "versions" / FIRST)
    manifest = {"runtime": run_runtime_field(runtime)}
    assert recorded_runtime(manifest) == FIRST


@pytest.mark.parametrize(
    "field",
    [7, "geheim", ["geheim"]],
    ids=["zahl", "text", "liste"],
)
def test_recorded_runtime_rejects_wrong_type(field):
    with pytest.raises(RuntimeVersionError) as caught:
        recorded_runtime({"runtime": field})
    assert str(caught.value) == "manifest.json: runtime"
    assert "7" not in str(caught.value)
    assert "geheim" not in str(caught.value)


def test_recorded_runtime_rejects_missing_id():
    with pytest.raises(RuntimeVersionError) as caught:
        recorded_runtime({"runtime": {}})
    assert str(caught.value) == "manifest.json: runtime.id"


@pytest.mark.parametrize(
    "value",
    [7, ["geheim"], "geheim"],
    ids=["zahl", "liste", "muster"],
)
def test_recorded_runtime_rejects_invalid_id(value):
    with pytest.raises(RuntimeVersionError) as caught:
        recorded_runtime({"runtime": {"id": value}})
    assert str(caught.value) == "manifest.json: runtime.id"
    assert "7" not in str(caught.value)
    assert "geheim" not in str(caught.value)


def test_recorded_runtime_rejects_unknown_key_without_value():
    with pytest.raises(RuntimeVersionError) as caught:
        recorded_runtime({"runtime": {"id": FIRST, "extra": "geheim"}})
    assert str(caught.value) == "manifest.json: runtime.extra"
    assert "geheim" not in str(caught.value)
