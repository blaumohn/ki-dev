"""Haltantworten lassen sich unmittelbar als JSON übernehmen."""

import json
import shlex

import pytest

from tests.test_runner_cli_package import invoke
from tests.test_runner_cli_resume import continued
from tests.test_runner_halt_hint import pause
from tests.test_runner_halt_hint import project as project


def decision(tmp_path, project, monkeypatch):
    pause(tmp_path, project, monkeypatch)
    _, document = continued(tmp_path, "--answer", '{"event":"answer"}')
    assert document["state"] == "implement.decision"
    return document


def test_status_shows_ready_commands(tmp_path, project, monkeypatch):
    document = decision(tmp_path, project, monkeypatch)
    assert document["next"] == (
        "ki-dev -f implement resume r7 --answer ANTWORT_JSON"
    )
    assert document["answers"] == [
        "accept", "approve", "correct", "source",
    ]
    commands = [
        shlex.split(command) for command in document["commands"]
    ]
    assert commands == [
        ["ki-dev", "-f", "implement", "resume", "r7", "--answer",
         _example(event)]
        for event in document["answers"]
    ]


def _example(event):
    """Beispielantwort; ``correct`` verlangt den Entscheidungstext."""
    extra = {"decision_text": "…"} if event == "correct" else {}
    return json.dumps({"event": event} | extra)


@pytest.mark.parametrize("answer", ["correct", '{"event": "unknown"}'])
def test_invalid_answer_shows_allowed_json(
    tmp_path, project, monkeypatch, answer,
):
    decision(tmp_path, project, monkeypatch)
    result = invoke(tmp_path, "resume", "r7", "--answer", answer)
    assert result.exit_code != 0
    for event in ("accept", "approve", "correct", "source"):
        assert _example(event) in result.stderr
