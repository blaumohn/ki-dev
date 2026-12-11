"""Status: Hinweise der Halt-Notiz und abgebrochene Läufe."""

import json
import shlex

from ki_dev.run_store import RunStore
from tests.test_runner_blocked_review_turn import _agents
from tests.test_runner_cli_package import invoke, profile, writing_mock
from tests.test_runner_cli_package import project as project
from tests.test_runner_cli_reconcile import aborted
from tests.test_runner_cli_resume import start, store


def test_status_shows_handoff_answers(tmp_path, project, monkeypatch):
    _agents(monkeypatch, [
        {"event": "blocked", "feedback": "Voraussetzung fehlt"},
    ], [])
    initial = start(tmp_path, profile(tmp_path, project))
    assert initial["state"] == "implement.blocked"
    assert initial["status"] == "awaiting_input"
    record = store(tmp_path).load_record()
    note_path = (store(tmp_path).run_dir / "handoffs" /
                 f"rev{record['revision']:06d}-awaiting_input.json")
    note = json.loads(note_path.read_text())

    result = invoke(tmp_path, "status", "r7")
    assert result.exit_code == 0, result.output
    document = json.loads(result.stdout)
    assert document["next"] == note["next"]
    assert document["next"] == (
        "ki-dev -f implement resume r7 --answer ANTWORT_JSON"
    )
    event = note["output_schema"]["properties"]["event"]
    assert document["answers"] == event["enum"]
    assert document["answers"] == ["accept", "correct"]


def test_finished_status_has_no_handoff_hints(
    tmp_path, project, monkeypatch,
):
    writing_mock(monkeypatch)
    result = start(tmp_path, profile(tmp_path, project))
    assert result["status"] == "finished"

    result = invoke(tmp_path, "status", "r7")
    assert result.exit_code == 0, result.output
    document = json.loads(result.stdout)
    assert "next" not in document
    assert "answers" not in document


def test_writer_active_follows_real_lock(tmp_path):
    run_store = RunStore(tmp_path, "r7")
    lock = tmp_path / ".r7.lock"
    assert run_store.writer_active() is False
    assert not lock.exists()
    with run_store.acquire_writer():
        assert run_store.writer_active() is True
    assert run_store.writer_active() is False


def _files(root):
    return {
        path: (path.read_bytes(), path.stat().st_mtime_ns)
        for path in root.rglob("*") if path.is_file()
    }


def test_status_names_resume_for_aborted_run(
    tmp_path, project, monkeypatch,
):
    aborted(tmp_path, project, monkeypatch)
    run = store(tmp_path)
    assert run.load_record()["status"] == "running"
    before = _files(tmp_path / "runs")

    result = invoke(tmp_path, "status", "r7")
    assert result.exit_code == 0, result.output
    document = json.loads(result.stdout)
    assert document["status"] == "aborted"
    assert document["next"] == "ki-dev -f implement resume r7"
    assert document["state"] in document["reason"]
    assert _files(tmp_path / "runs") == before
    assert run.load_record()["status"] == "running"
    history = invoke(tmp_path, "history", "r7")
    assert "aborted" in history.output.splitlines()[-1]

    # Der genannte Befehl führt den nicht wiederholbaren Aufruf in
    # den Abgleich; status und Halt-Notiz nennen resume, nie reconcile.
    command = shlex.split(document["next"])
    assert command[:3] == ["ki-dev", "-f", "implement"]
    result = invoke(tmp_path, *command[3:])
    assert json.loads(result.stdout)["status"] == "uncertain"
    document = json.loads(invoke(tmp_path, "status", "r7").stdout)
    expected = "ki-dev -f implement resume r7 --reconcile-result DATEI"
    assert document["status"] == "uncertain"
    assert document["next"] == expected
    record = run.load_record()
    note = run.run_dir / "handoffs" / (
        f"rev{record['revision']:06d}-uncertain.json"
    )
    assert json.loads(note.read_text())["next"] == expected


def test_status_of_live_writer_stays_running(
    tmp_path, project, monkeypatch,
):
    aborted(tmp_path, project, monkeypatch)
    with store(tmp_path).acquire_writer():
        result = invoke(tmp_path, "status", "r7")
    assert result.exit_code == 0, result.output
    document = json.loads(result.stdout)
    assert document["status"] == "running"
    assert "next" not in document


def _after_record_read(monkeypatch, action):
    """Nach dem ersten Lesen des Datensatzes ``action`` ausführen."""
    load_record = RunStore.load_record
    calls = []

    def wrapped(self):
        record = load_record(self)
        if not calls:
            calls.append(action())
        return record

    monkeypatch.setattr(RunStore, "load_record", wrapped)
    return calls


def test_status_of_ending_run_stays_running(
    tmp_path, project, monkeypatch,
):
    aborted(tmp_path, project, monkeypatch)
    handle = store(tmp_path).acquire_writer()
    try:
        calls = _after_record_read(monkeypatch, handle.close)
        result = invoke(tmp_path, "status", "r7")
    finally:
        handle.close()
    assert calls, "Datensatz wurde nicht gelesen"
    assert result.exit_code == 0, result.output
    document = json.loads(result.stdout)
    assert document["status"] == "running"
    assert "next" not in document


def test_status_of_starting_run_stays_running(
    tmp_path, project, monkeypatch,
):
    aborted(tmp_path, project, monkeypatch)
    calls = _after_record_read(
        monkeypatch, store(tmp_path).acquire_writer
    )
    try:
        result = invoke(tmp_path, "status", "r7")
    finally:
        for handle in calls:
            handle.close()
    assert calls, "Datensatz wurde nicht gelesen"
    assert result.exit_code == 0, result.output
    document = json.loads(result.stdout)
    assert document["status"] == "running"
    assert "next" not in document
