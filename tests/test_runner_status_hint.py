"""Status zeigt Hinweise aus der Halt-Notiz."""

import json

from tests.test_runner_blocked_review_turn import _agents
from tests.test_runner_cli_package import invoke, profile, writing_mock
from tests.test_runner_cli_package import project as project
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
