"""Ein materialize-Lauf nennt am Entscheidungshalt je Antwort ihre
Wirkung, mit eingesetzter Bead-ID."""

import json

from typer.testing import CliRunner

from ki_dev.flow.model import load_flow
from ki_dev.runner import cli
from tests.test_flow_map_start import (  # noqa: F401
    PASS,
    _start_materialize,
    _written,
    project,
)

DECISION = "materialize.decision"


def _status(tmp_path):
    result = CliRunner().invoke(
        cli.commands(load_flow("materialize"), tmp_path / "flow.toml"),
        ["status", "planung", "--runs-dir", str(tmp_path / "runs")],
    )
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout)


def _inbox_lines(tmp_path):
    """Folgeschrittzeilen der Inbox-Eingabe am Entscheidungshalt."""
    inbox = tmp_path / "runs" / "planung" / "inbox"
    (text,) = [
        p.read_text(encoding="utf-8")
        for p in sorted(inbox.glob("*.input.md"))
        if f"Zustand {DECISION};" in p.read_text(encoding="utf-8")
    ]
    head = text.index(f"Zustand {DECISION};")
    return [
        line for line in text[head:].splitlines()
        if line.startswith("- ")
    ]


def test_materialize_decision_names_effects(
    tmp_path, project, monkeypatch,  # noqa: F811
):
    monkeypatch.setattr(cli, "read_issue", _written(tmp_path))
    decision = {**PASS, "event": "decision", "detail": "Umfang?"}
    result = _start_materialize(tmp_path, project, [decision])
    if result.exception:
        raise result.exception
    assert result.exit_code == 0, result.output
    document = json.loads(result.stdout)
    assert document["state"] == DECISION
    status = _status(tmp_path)
    effects = status["answer_effects"]
    assert list(effects) == status["answers"] == [
        "accept", "correct", "source",
    ]
    assert effects == document["answer_effects"]
    assert "x-1" in effects["accept"]
    assert "{bead}" not in effects["accept"]
    flow = load_flow("materialize")
    assert sorted(_inbox_lines(tmp_path)) == sorted(
        f"- {event} → {flow.candidates(DECISION, event)[0].target}: "
        f"{text}"
        for event, text in effects.items()
    )
