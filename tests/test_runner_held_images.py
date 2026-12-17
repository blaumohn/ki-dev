"""Gehaltene Agent-Images nicht beendeter Läufe (Laufschutz)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner.held_images import (
    HeldImage,
    UnreadableRecord,
    held_images,
    image_reference,
    main,
)

SRC = Path(__file__).resolve().parents[1] / "src"


def run_record(status: str, image: str | None = None) -> dict:
    """Kleinster Datensatz nach RECORD_SCHEMA mit Status."""
    task = {} if image is None else {"agent_image": image}
    return {
        "flow": "ablauf", "status": status, "digest": "d",
        "machine": {}, "pending": None, "data": {"task": task},
        "limits": {}, "halt_reason": None, "revision": 0, "line": 0,
        "attempts": 0,
    }


def legacy_record() -> dict:
    """Kleinster Datensatz im Format des alten Ausführers."""
    return {
        "schema_version": 4, "run": {"state": ["s"], "history": {}},
        "pending": None, "data": {"task": {}},
    }


def save_run(root: Path, repo: str, run_id: str, record) -> Path:
    store = RunStore(root / repo, run_id)
    store.save_record(record)
    return store.record_path


def test_open_runs_of_all_repos_hold_their_images(tmp_path):
    save_run(tmp_path, "b-repo", "lauf", run_record("halted", "x:v-1"))
    save_run(tmp_path, "a-repo", "lauf", run_record("running", "x:v-2"))
    assert held_images(tmp_path) == [
        HeldImage("x:v-1", "b-repo", "lauf"),
        HeldImage("x:v-2", "a-repo", "lauf"),
    ]


def test_same_run_id_in_two_repos_gives_two_entries(tmp_path):
    save_run(tmp_path, "a-repo", "fix", run_record("halted", "x:v-1"))
    save_run(tmp_path, "b-repo", "fix", run_record("halted", "x:v-1"))
    assert held_images(tmp_path) == [
        HeldImage("x:v-1", "a-repo", "fix"),
        HeldImage("x:v-1", "b-repo", "fix"),
    ]


def test_finished_run_holds_nothing(tmp_path):
    save_run(tmp_path, "repo", "alt", run_record("finished", "x:v-1"))
    assert held_images(tmp_path) == []


@pytest.mark.parametrize("task", [{}, None])
def test_run_without_agent_image_holds_nothing(tmp_path, task):
    record = run_record("halted")
    if task is None:
        del record["data"]["task"]
    save_run(tmp_path, "repo", "lauf", record)
    assert held_images(tmp_path) == []


def test_entries_without_record_are_skipped(tmp_path):
    (tmp_path / "repo/leer").mkdir(parents=True)
    (tmp_path / "repo/lauf.lock").write_text("")
    (tmp_path / "datei").write_text("")
    save_run(tmp_path, "repo", "lauf", run_record("halted", "x:v-1"))
    assert held_images(tmp_path) == [HeldImage("x:v-1", "repo", "lauf")]


def test_missing_root_holds_nothing(tmp_path):
    assert held_images(tmp_path / "runs") == []


@pytest.mark.parametrize(
    ("name", "reference"),
    [
        ("ki-dev-agent", "ki-dev-agent:latest"),
        ("ki-dev-agent:v-1", "ki-dev-agent:v-1"),
        ("host:5000/ki-dev-agent", "host:5000/ki-dev-agent:latest"),
        ("host:5000/ki-dev-agent:v-1", "host:5000/ki-dev-agent:v-1"),
        ("ki-dev-agent@sha256:abc", None),
        ("ki-dev-agent:v-1@sha256:abc", None),
    ],
)
def test_image_reference_matches_docker_image_ls(name, reference):
    assert image_reference(name) == reference


def test_name_without_tag_holds_latest(tmp_path):
    save_run(tmp_path, "repo", "lauf", run_record("halted", "x"))
    held = HeldImage("x:latest", "repo", "lauf")
    assert held_images(tmp_path) == [held]


def test_digest_reference_holds_nothing(tmp_path):
    record = run_record("halted", "x@sha256:abc")
    save_run(tmp_path, "repo", "lauf", record)
    assert held_images(tmp_path) == []


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda r: r["data"]["task"].update(agent_image=" "),
         "data.task.agent_image: pattern"),
        (lambda r: r["data"]["task"].update(agent_image=7),
         "data.task.agent_image: type"),
        (lambda r: r["data"].update(task="geheim"), "data.task: type"),
        (lambda r: r.pop("status"), "status: required"),
        (lambda r: r.update(status=["geheim"]), "status: type"),
    ],
)
def test_record_outside_contract_names_field_path(
    tmp_path, change, reason
):
    record = run_record("halted", "x:v-1")
    change(record)
    path = save_run(tmp_path, "repo", "lauf", record)
    with pytest.raises(UnreadableRecord) as caught:
        held_images(tmp_path)
    assert str(caught.value) == f"{path}: {reason}"
    assert "geheim" not in str(caught.value)


def test_legacy_record_holds_nothing(tmp_path):
    save_run(tmp_path, "repo", "alt", legacy_record())
    assert held_images(tmp_path) == []


def test_legacy_record_beside_open_run_keeps_its_image(tmp_path):
    save_run(tmp_path, "repo", "alt", legacy_record())
    save_run(tmp_path, "repo", "lauf", run_record("halted", "x:v-1"))
    assert held_images(tmp_path) == [HeldImage("x:v-1", "repo", "lauf")]


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda r: r["data"]["task"].update(agent_image="geheim"),
         "data.task.agent_image: not"),
        (lambda r: r.update(schema_version="geheim"),
         "schema_version: const"),
        (lambda r: r.update(schema_version=3), "schema_version: const"),
        (lambda r: r.update(status="geheim"),
         "status: additionalProperties"),
        (lambda r: r["run"].pop("history"), "run.history: required"),
    ],
)
def test_legacy_record_outside_its_format_names_field_path(
    tmp_path, change, reason
):
    record = legacy_record()
    record["run"]["state"] = ["geheim"]
    change(record)
    path = save_run(tmp_path, "repo", "alt", record)
    with pytest.raises(UnreadableRecord) as caught:
        held_images(tmp_path)
    assert str(caught.value) == f"{path}: {reason}"
    assert "geheim" not in str(caught.value)


def test_record_that_is_no_object_is_unreadable(tmp_path):
    path = save_run(tmp_path, "repo", "lauf", ["geheim"])
    with pytest.raises(UnreadableRecord) as caught:
        held_images(tmp_path)
    assert str(caught.value) == f"{path}: $: type"


@pytest.mark.parametrize(
    ("content", "reason"),
    [(b"{geheim", "ungültiges JSON"), (b"\xff", "ungültige Kodierung")],
)
def test_broken_record_file_is_unreadable(tmp_path, content, reason):
    path = save_run(tmp_path, "repo", "lauf", {})
    path.write_bytes(content)
    with pytest.raises(UnreadableRecord) as caught:
        held_images(tmp_path)
    assert str(caught.value) == f"{path}: {reason}"


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (PermissionError(13, "Permission denied"), "Permission denied"),
        (RunStoreError("fehlt"), "verschwunden"),
    ],
)
def test_record_that_cannot_be_read_names_path(
    tmp_path, monkeypatch, error, reason
):
    path = save_run(tmp_path, "repo", "lauf", run_record("halted"))

    def fail(_store):
        raise error from FileNotFoundError(2, "No such file")

    monkeypatch.setattr(RunStore, "load_record", fail)
    with pytest.raises(UnreadableRecord) as caught:
        held_images(tmp_path)
    assert str(caught.value) == f"{path}: {reason}"


def test_other_store_error_stays_visible(tmp_path, monkeypatch):
    save_run(tmp_path, "repo", "lauf", run_record("halted"))
    error = RunStoreError("unerwartet")

    def fail(_store):
        raise error

    monkeypatch.setattr(RunStore, "load_record", fail)
    with pytest.raises(RunStoreError) as caught:
        held_images(tmp_path)
    assert caught.value is error


def test_root_that_is_no_folder_is_unreadable(tmp_path):
    root = tmp_path / "runs"
    root.write_text("")
    with pytest.raises(UnreadableRecord) as caught:
        held_images(root)
    assert caught.value.path == root


def test_cli_prints_image_and_run(tmp_path, capsys):
    save_run(tmp_path, "repo", "lauf", run_record("halted", "x:v-1"))
    assert main([str(tmp_path)]) == 0
    assert capsys.readouterr().out == "x:v-1\trepo/lauf\n"


def test_cli_reads_runs_root_from_xdg_state_home(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    root = tmp_path / "ki-dev/runs"
    save_run(root, "repo", "lauf", run_record("halted", "x:v-1"))
    assert main([]) == 0
    assert capsys.readouterr().out == "x:v-1\trepo/lauf\n"


def test_cli_reports_unreadable_record(tmp_path, capsys):
    record = run_record("halted", "x:v-1")
    record["status"] = 1
    path = save_run(tmp_path, "repo", "lauf", record)
    assert main([str(tmp_path)]) == 1
    output = capsys.readouterr()
    assert output.out == ""
    assert output.err == f"held_images: {path}: status: type\n"


def test_cli_passes_legacy_record(tmp_path, capsys):
    save_run(tmp_path, "repo", "alt", legacy_record())
    assert main([str(tmp_path)]) == 0
    assert capsys.readouterr().out == ""


def test_cli_reports_legacy_record_with_image(tmp_path, capsys):
    record = legacy_record()
    record["data"]["task"]["agent_image"] = "x:v-1"
    path = save_run(tmp_path, "repo", "alt", record)
    assert main([str(tmp_path)]) == 1
    output = capsys.readouterr()
    assert output.out == ""
    assert output.err == (
        f"held_images: {path}: data.task.agent_image: not\n"
    )


def test_cli_rejects_extra_arguments(tmp_path):
    with pytest.raises(SystemExit) as caught:
        main([str(tmp_path), "zuviel"])
    assert caught.value.code == 2


def test_reading_needs_no_package_besides_jsonschema():
    """host_python fällt ohne Projekt-venv auf python3 zurück."""
    probe = (
        f"import sys; sys.path.insert(0, {str(SRC)!r}); "
        "import json, ki_dev.runner.held_images; "
        "print(json.dumps([m.split('.')[0] for m in sys.modules]))"
    )
    loaded = json.loads(subprocess.run(
        [sys.executable, "-I", "-c", probe],
        capture_output=True, text=True, check=True, timeout=60,
    ).stdout)
    foreign = {"plumbum", "typer", "rich", "statemachine"}
    assert not foreign & set(loaded)
