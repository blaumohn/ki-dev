"""Bereinigung alter Runtime-Versionen (ki_dev.runtime_cleanup)."""

import json
import os
import shutil
import sys
import threading

import pytest
from plumbum import local

from ki_dev import runtime_cleanup
from ki_dev.run_store import RunStore
from ki_dev.runtime_cleanup import (
    SUSPENDED,
    CleanupError,
    clean,
    list_commands,
    main,
)
from ki_dev.runtime_version import activate, switch_lock
from ki_dev.runtime_version import main as runtime_version_main
from tests.test_runtime_version import make_version

OLD = "20261128T120000000000Z-abcdef012345"
ACTIVE = "20261128T120000000001Z-abcdef012345"
OWN = "20261128T120000000002Z-abcdef012345-dirty"


@pytest.fixture
def data(tmp_path):
    """DATA mit alter, aktiver und eigener Version und leerer Liste."""
    data = tmp_path / "data/ki-dev"
    for version_id in (OLD, ACTIVE, OWN):
        make_version(data, version_id)
    (data / "current").symlink_to(f"versions/{ACTIVE}")
    (data / "runs-dirs").write_text("")
    return data


@pytest.fixture
def runs(tmp_path):
    return tmp_path / "state/ki-dev/runs"


def no_processes():
    return []


def must_not_run():
    raise AssertionError("ps darf nicht laufen")


def versions(data):
    return sorted(path.name for path in (data / "versions").iterdir())


def add_run(folder, run_id, runtime, record=None):
    """Lauf ``folder/run_id`` mit ``manifest.runtime`` und Datensatz."""
    store = RunStore(folder, run_id)
    field = None if runtime is None else {"id": runtime}
    store.initialize({"runtime": field})
    if record is not None:
        store.save_record(record)
    return store


def test_unused_version_is_removed(data, runs):
    lines = clean(data, runs, OWN, no_processes)
    assert lines == [f"Bereinigt: {OLD}"]
    assert versions(data) == [ACTIVE, OWN]


@pytest.mark.parametrize(("own", "kept"), [
    (None, [ACTIVE]),
    (OWN, [ACTIVE, OWN]),
])
def test_active_and_own_version_stay(data, runs, own, kept):
    clean(data, runs, own, no_processes)
    assert versions(data) == kept


def test_running_process_holds_version(data, runs):
    def commands():
        return [f"/x/versions/{OLD}/venv/bin/python -I -m ki_dev"]

    lines = clean(data, runs, OWN, commands)
    assert lines == [f"Behalten: {OLD} (Prozess)"]
    assert OLD in versions(data)


@pytest.mark.parametrize("record", [None, {"status": "awaiting_input"}])
def test_open_run_under_runs_root_holds_version(data, runs, record):
    add_run(runs / "repo", "0036", OLD, record)
    lines = clean(data, runs, OWN, no_processes)
    assert lines == [f"Behalten: {OLD} (Lauf repo/0036)"]
    assert OLD in versions(data)


def test_open_run_in_listed_folder_holds_version(data, runs, tmp_path):
    folder = tmp_path / "bewerbungen/runs"
    add_run(folder, "0037", OLD, {"status": "running"})
    (data / "runs-dirs").write_text(f"{folder}\n")
    lines = clean(data, runs, OWN, no_processes)
    assert lines == [f"Behalten: {OLD} (Lauf {folder}/0037)"]
    assert OLD in versions(data)


def test_finished_run_holds_nothing(data, runs, tmp_path):
    folder = tmp_path / "listed"
    add_run(runs / "repo", "0001", OLD, {"status": "finished"})
    add_run(folder, "0002", OLD, {"status": "finished"})
    add_run(folder, "0003", None)
    (runs / "repo/0001.lock").touch()
    (data / "runs-dirs").write_text(f"{folder}\n")
    assert clean(data, runs, OWN, no_processes) == [f"Bereinigt: {OLD}"]


def test_without_candidates_nothing_is_read(data, runs):
    shutil.rmtree(data / "versions" / OLD)
    (data / "runs-dirs").write_text("relativ\n")
    runs.mkdir(parents=True)
    (runs / "repo").mkdir()
    (runs / "repo/kaputt").mkdir()
    (runs / "repo/kaputt/manifest.json").write_text("{")
    assert clean(data, runs, OWN, must_not_run) == []


def test_missing_list_suspends_cleanup(data, runs):
    (data / "runs-dirs").unlink()
    (runs / "repo/kaputt").mkdir(parents=True)
    (runs / "repo/kaputt/manifest.json").write_text("{")
    assert clean(data, runs, OWN, must_not_run) == [SUSPENDED]
    assert versions(data) == [OLD, ACTIVE, OWN]
    assert SUSPENDED == (
        "Bereinigung ausgesetzt: DATA/runs-dirs fehlt; vorhandene "
        "Laufordner eintragen (leere Datei: keine)"
    )


def test_listed_folder_without_directory_is_reported(
    data, runs, tmp_path
):
    missing = tmp_path / "weg"
    (data / "runs-dirs").write_text(f"{missing}\n")
    assert clean(data, runs, OWN, no_processes) == [
        f"Laufordner fehlt: {missing}", f"Bereinigt: {OLD}",
    ]


def test_real_process_holds_version(data, runs, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(data.parent))
    binary = data / "versions" / OLD / "venv/bin/sleep"
    binary.parent.mkdir(parents=True)
    binary.symlink_to(shutil.which("sleep"))
    process = local[str(binary)].popen(["30"])
    try:
        lines = clean(data, runs, OWN, list_commands)
    finally:
        process.kill()
        process.wait()
    assert lines == [f"Behalten: {OLD} (Prozess)"]
    assert OLD in versions(data)


def fake_ps(tmp_path, body):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    ps = bin_dir / "ps"
    ps.write_text(f"#!/bin/sh\necho GEHEIM\necho GEHEIM >&2\n{body}\n")
    ps.chmod(0o755)
    return bin_dir


@pytest.mark.parametrize(("body", "message"), [
    (None, "ps nicht gefunden"),
    ("exit 3", "ps: Exitstatus 3"),
    (
        f"exec {shutil.which('sleep')} 5",
        "ps: keine Antwort binnen 0.2 s",
    ),
])
def test_ps_errors_delete_nothing(
    data, runs, tmp_path, monkeypatch, body, message
):
    bin_dir = tmp_path / "bin"
    if body is None:
        bin_dir.mkdir()
    else:
        fake_ps(tmp_path, body)
    monkeypatch.setattr(runtime_cleanup, "PS_TIMEOUT_S", 0.2)
    monkeypatch.setenv("XDG_DATA_HOME", str(data.parent))
    with (
        local.env(PATH=str(bin_dir)),
        pytest.raises(CleanupError) as raised,
    ):
        clean(data, runs, OWN, list_commands)
    assert str(raised.value) == message
    assert "GEHEIM" not in str(raised.value)
    assert versions(data) == [OLD, ACTIVE, OWN]


def write_manifest(runs, text):
    folder = runs / "repo/0001"
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text(text)
    return folder


@pytest.mark.parametrize(("case", "field"), [
    ("manifest", "manifest.json"),
    ("runtime", "manifest.json: runtime.id"),
    ("status", "record.json: status"),
    ("marker", "runtime.json: dirty"),
])
def test_invalid_data_deletes_nothing(data, runs, case, field):
    if case == "manifest":
        folder = write_manifest(runs, '{"GEHEIM"')
    elif case == "runtime":
        folder = write_manifest(runs, '{"runtime": {"id": "GEHEIM"}}')
    elif case == "status":
        store = add_run(runs / "repo", "0001", OLD, {"status": 7})
        folder = store.run_dir
    else:
        folder = data / "versions" / OLD
        marker = folder / "runtime.json"
        content = json.loads(marker.read_text())
        marker.write_text(json.dumps({**content, "dirty": "GEHEIM"}))
    with pytest.raises(CleanupError) as raised:
        clean(data, runs, OWN, no_processes)
    message = str(raised.value)
    assert message.startswith(str(folder))
    assert message.endswith(field)
    assert "GEHEIM" not in message
    assert versions(data) == [OLD, ACTIVE, OWN]


def test_invalid_record_behind_holding_run_deletes_nothing(data, runs):
    """Auch hinter einem haltenden Lauf bleibt ein Datensatzfehler."""
    add_run(runs / "repo", "0001", ACTIVE, {"status": "running"})
    add_run(runs / "repo", "0002", OLD)
    store = add_run(runs / "repo", "0003", OLD, {"status": 7})
    with pytest.raises(CleanupError) as raised:
        clean(data, runs, None, no_processes)
    assert str(raised.value) == f"{store.record_path}: status"
    assert versions(data) == [OLD, ACTIVE, OWN]


def test_invalid_list_deletes_nothing(data, runs):
    (data / "runs-dirs").write_text("GEHEIM/relativ\n")
    with pytest.raises(CleanupError) as raised:
        clean(data, runs, OWN, must_not_run)
    assert str(raised.value) == (
        f"{data / 'runs-dirs'}:1: kein absoluter Pfad"
    )
    assert versions(data) == [OLD, ACTIVE, OWN]


def test_failed_rmtree_leaves_no_selectable_version(
    data, runs, monkeypatch, capsys
):
    def fail(path):
        raise PermissionError(13, "Keine Berechtigung", str(path))

    monkeypatch.setattr(runtime_cleanup.shutil, "rmtree", fail)
    with pytest.raises(CleanupError) as raised:
        clean(data, runs, OWN, no_processes)
    assert str(raised.value) == (
        f"{data / 'versions' / OLD}: Keine Berechtigung"
    )
    assert (data / "versions" / OLD).is_dir()
    # Weg von make runtime-list: runtime_version list.
    monkeypatch.setenv("XDG_DATA_HOME", str(data.parent))
    capsys.readouterr()
    assert runtime_version_main(["list"]) == 0
    assert capsys.readouterr().out == f"* {ACTIVE}\n  {OWN}\n"


def hold_switch_lock(data, action):
    """``action`` im Thread starten, während der Test die Sperre hält.

    Liefert, ob ``action`` vor dem Freigeben fertig war.
    """
    thread = threading.Thread(target=action)
    with switch_lock(data):
        thread.start()
        thread.join(0.5)
        finished_early = not thread.is_alive()
    thread.join(10)
    assert not thread.is_alive()
    return finished_early


def test_activate_waits_for_switch_lock(data):
    own = data / "versions" / OWN

    def action():
        activate(own)

    assert hold_switch_lock(data, action) is False
    assert (data / "current").resolve() == own.resolve()


def test_clean_waits_for_switch_lock(data, runs):
    entered = threading.Event()
    result = []

    def commands():
        entered.set()
        return []

    def action():
        result.extend(clean(data, runs, OWN, commands))

    assert hold_switch_lock(data, action) is False
    assert entered.is_set()
    assert result == [f"Bereinigt: {OLD}"]


def test_activate_blocks_while_clean_holds_lock(data, runs):
    """Gegenrichtung: activate wartet, bis clean fertig ist."""
    inside = threading.Event()
    release = threading.Event()

    def commands():
        inside.set()
        assert release.wait(10)
        return []

    worker = threading.Thread(
        target=clean, args=(data, runs, OWN, commands)
    )
    worker.start()
    assert inside.wait(10)
    switcher = threading.Thread(
        target=activate, args=(data / "versions" / OWN,)
    )
    switcher.start()
    switcher.join(0.5)
    assert switcher.is_alive()
    assert (data / "current").readlink().name == ACTIVE
    release.set()
    worker.join(10)
    switcher.join(10)
    assert (data / "current").readlink().name == OWN


def test_docstring_names_residual_risks():
    doc = runtime_cleanup.__doc__
    for mark in ("(a)", "(b)", "(c)"):
        assert mark in doc
    assert "von Hand einen Einstieg" in doc
    assert "Rückfallbefehl älterer Bauten" in doc
    assert "--runs-dir" in doc


def test_main_reports_errors_on_stderr(data, monkeypatch, capsys):
    (data / "runs-dirs").write_text("relativ\n")
    monkeypatch.setenv("XDG_DATA_HOME", str(data.parent))
    monkeypatch.setenv("XDG_STATE_HOME", str(data.parent / "state"))
    own = data / "versions" / OWN / "venv"
    monkeypatch.setattr(sys, "prefix", str(own))
    assert main() == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("runtime_cleanup: ")
    assert versions(data) == [OLD, ACTIVE, OWN]


def test_main_prints_lines(data, monkeypatch, capsys):
    (data / "runs-dirs").unlink()
    monkeypatch.setenv("XDG_DATA_HOME", str(data.parent))
    monkeypatch.setenv("XDG_STATE_HOME", str(data.parent / "state"))
    own = data / "versions" / OWN / "venv"
    monkeypatch.setattr(sys, "prefix", str(own))
    assert main() == 0
    assert capsys.readouterr().out == f"{SUSPENDED}\n"
    assert os.path.isdir(data / "versions" / OLD)
