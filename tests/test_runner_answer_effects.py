"""Halt-Meldung, status und Inbox nennen je Antwort ihre Wirkung."""

import json

import pytest

from ki_dev.adapter.mock import MockAnswers
from ki_dev.flow.model import load_flow
from tests.inbox_review import review_handoffs, review_via_inbox
from tests.test_flow_package_external import (  # noqa: F401
    external_package,
    payload_package,
    run_payload,
)
from tests.test_runner_cli_package import invoke, profile, writing_mock
from tests.test_runner_cli_package import project as project_fixture
from tests.test_runner_cli_resume import continued, start, store
from tests.test_runner_halt_hint import pause, verdict

FLOW = load_flow("implement")
DECISION = "implement.decision"


@pytest.fixture
def project(tmp_path, monkeypatch):
    return project_fixture.__wrapped__(tmp_path, monkeypatch)


def hint(state, event, target):
    (edge,) = [
        t for t in FLOW.candidates(state, event) if t.target == target
    ]
    return edge.hint


def status(tmp_path):
    result = invoke(tmp_path, "status", "r7")
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout)


def inbox_lines(tmp_path, state):
    """Folgeschrittzeilen der letzten Inbox-Eingabe in ``state``."""
    inbox = store(tmp_path).run_dir / "inbox"
    inputs = sorted(inbox.glob("*.input.md"))
    (text,) = [
        p.read_text() for p in inputs
        if f"Zustand {state};" in p.read_text()
    ][-1:]
    head = text.index(f"Zustand {state};")
    return [
        line for line in text[head:].splitlines()
        if line.startswith("- ")
    ]


def judged(tmp_path, project, monkeypatch, *options):
    """Lauf bis zum Urteil decision; mit ``options`` hält der Umsetzer
    zuerst an, und resume läuft mit diesen Vorlaufoptionen weiter."""
    writing_mock(monkeypatch)
    review = verdict("decision", detail="Abweichung")
    path = profile(tmp_path, project, review=[review])
    if not options:
        document = start(tmp_path, path)
    else:
        ask, blocked = MockAnswers.ask, [True]

        def paused(self, request):
            if blocked:
                raise OSError("Pause vor der Bearbeitung")
            return ask(self, request)

        monkeypatch.setattr(MockAnswers, "ask", paused)
        assert start(tmp_path, path)["status"] == "stopped"
        blocked.clear()
        _, document = continued(tmp_path, *options)
    assert document["state"] == DECISION
    return document


def effect_lines(document):
    """Erwartete Inbox-Zeilen: je Antwort Ziel und Wirkung."""
    return sorted(
        f"- {event} → {FLOW.candidates(DECISION, event)[0].target}: "
        f"{document['answer_effects'][event]}"
        for event in document["answers"]
    )


def test_decision_halt_names_effects(tmp_path, project, monkeypatch):
    document = judged(tmp_path, project, monkeypatch)
    for shown in (document, status(tmp_path)):
        assert list(shown["answer_effects"]) == shown["answers"]
    effects = document["answer_effects"]
    assert effects["accept"] == hint(DECISION, "accept", "finished")
    assert effects["approve"] == hint(
        DECISION, "approve", "implement.freeze"
    )
    assert sorted(inbox_lines(tmp_path, DECISION)) == (
        effect_lines(document)
    )


def test_answer_after_pause_lists_decision_answers(
    tmp_path, project, monkeypatch,
):
    pause(tmp_path, project, monkeypatch)
    _, document = continued(tmp_path, "--answer", '{"event":"answer"}')
    assert document["state"] == DECISION
    assert sorted(inbox_lines(tmp_path, DECISION)) == (
        effect_lines(document)
    )


def test_partial_run_marks_approve_refused(
    tmp_path, project, monkeypatch,
):
    document = judged(
        tmp_path, project, monkeypatch,
        "--preflight-skip", "profile-unit=gezielt ausgelassen",
    )
    effect = document["answer_effects"]["approve"]
    assert effect.startswith("abgewiesen, Wächter gilt nicht: ")
    assert "checks_deferred" in effect and "full_checks" in effect
    (line,) = [
        line for line in inbox_lines(tmp_path, DECISION)
        if line.startswith("- approve")
    ]
    assert line.endswith(": " + effect)
    result = invoke(
        tmp_path, "resume", "r7", "--answer", '{"event":"approve"}',
    )
    assert result.exit_code == 2, result.output
    assert "approve abgewiesen" in result.output


def test_blocked_halt_names_review_hints(
    tmp_path, project, monkeypatch,
):
    writing_mock(monkeypatch)
    path = profile(tmp_path, project)
    blocked = json.dumps({"event": "blocked", "feedback": "Lücke"})
    path.write_text(path.read_text().replace(
        "answers = ['{}', '{}']", f"answers = ['{blocked}']", 1,
    ))
    document = start(tmp_path, path)
    assert document["state"] == "implement.blocked"
    effects = document["answer_effects"]
    assert list(effects) == ["accept", "correct"]
    for event, edge in effects.items():
        (transition,) = FLOW.candidates("implement.blocked", event)
        assert edge == transition.hint


def review_prompts(tmp_path, project, monkeypatch, rounds):
    """Übergaben an das Review (über die Inbox, nur dort stehen die
    Folgeschritte): vor und nach einer Antwort mit Befund."""
    writing_mock(monkeypatch)
    path = profile(tmp_path, project)
    review_via_inbox(path)
    path.write_text(
        path.read_text()
        + f"\n[flow_limits]\nchanges_rounds={rounds}\n"
    )
    start(tmp_path, path)
    continued(tmp_path, "--answer", json.dumps(verdict()))
    return [
        text for text in review_handoffs(tmp_path)
        if "Zustand implement.review;" in text
    ]


def fix_line(prompt):
    (line,) = [
        line for line in prompt.splitlines()
        if line.startswith("- fix → ")
    ]
    return line


def test_review_with_rounds_left_names_correction(
    tmp_path, project, monkeypatch,
):
    first, *_ = review_prompts(tmp_path, project, monkeypatch, 2)
    correction = hint("implement.review", "fix", "implement.correction")
    assert fix_line(first) == (
        f"- fix → implement.correction: {correction}"
    )


def test_review_after_last_round_names_escalation(
    tmp_path, project, monkeypatch,
):
    _, last = review_prompts(tmp_path, project, monkeypatch, 1)
    # Ziel der Eskalation changes_rounds_exhausted, nicht correction.
    assert fix_line(last) == (
        "- fix → implement.review: "
        "Eskalation, Wächter gilt nicht: rounds_left"
    )


def test_legacy_halt_note_without_effects(
    tmp_path, project, monkeypatch,
):
    judged(tmp_path, project, monkeypatch)
    for note in (store(tmp_path).run_dir / "handoffs").glob("*.json"):
        content = json.loads(note.read_text())
        content.pop("answer_effects", None)
        note.write_text(json.dumps(content))
    document = status(tmp_path)
    assert document["answers"] == [
        "accept", "approve", "correct", "source",
    ]
    assert "answer_effects" not in document


def test_external_edge_without_hint(
    payload_package, tmp_path, capsys,  # noqa: F811
):
    flow = payload_package.read_text("utf-8")
    payload_package.write_text(
        flow.replace(', role = "reader"', ""), "utf-8",
    )
    result, run = run_payload(tmp_path, capsys, None)
    assert result["status"] == "awaiting_input"
    (note,) = (run.run_dir / "handoffs").glob("*awaiting_input.json")
    effects = json.loads(note.read_text())["answer_effects"]
    assert effects == {"answered": "(kein Hinweis im Ablauf)"}
