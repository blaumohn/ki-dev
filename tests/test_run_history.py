"""``history`` zeigt Ablauf, Menschenantwort und Abschluss.

Der neue Verlauf nennt Ereignisse und Beads-Diffs; die alte
Dateiliste je Worker und Freitextentscheidungen entfallen.
"""

import pytest

from ki_dev.runner.history_format import WIDTH
from tests.test_review_findings import _core
from tests.test_runner_cli_package import profile
from tests.test_runner_cli_package import project as project_fixture
from tests.test_runner_cli_resume import start
from tests.test_runner_history_human import (
    _agents,
    _bead_change,
    _continue,
    _shown,
)

CORRECT = (
    '{"event":"correct","decision_text":"Weiter mit Variante B"}'
)


@pytest.fixture
def project(tmp_path, monkeypatch):
    return project_fixture.__wrapped__(tmp_path, monkeypatch)


def test_history_names_changes_review_answers_and_finalization(
    monkeypatch, tmp_path, project,
):
    _agents(monkeypatch, [{}, {}], [
        _core(event="fix", detail="Test ergänzen",
              requirement_ref="AC1"),
        _core(),
    ])
    assert start(tmp_path, profile(tmp_path, project))["status"] == (
        "finished"
    )
    lines = _shown(tmp_path)
    assert lines[0] == "Lauf r7: finished nach 2 Runden"
    actions = [line.split() for line in lines if any(
        actor in line for actor in ("Umsetzer  ", "Review    ")
    )]
    assert [row[:4] for row in actions] == [
        ["Runde", "1", "Umsetzer", "done"],
        ["Runde", "1", "Review", "fix"],
        ["Runde", "2", "Umsetzer", "done"],
        ["Runde", "2", "Review", "PASS"],
    ]
    assert lines[-1].split()[0] == "Abschluss"
    assert all(len(line) <= WIDTH for line in lines)


def test_history_shows_halt_then_human_answer_before_next_review(
    monkeypatch, tmp_path, project,
):
    _agents(monkeypatch, [{}, {}], [
        _core(event="decision", detail="Kriterium widersprüchlich"),
        _core(),
    ])
    assert start(tmp_path, profile(tmp_path, project))["status"] == (
        "awaiting_input"
    )
    before = _shown(tmp_path)
    assert any("Review    decision:" in line for line in before)
    assert before[-1].split() == ["Halt", "awaiting_input"]
    assert _continue(
        tmp_path, "--answer", CORRECT,
    )["status"] == "finished"
    lines = _shown(tmp_path)
    relevant = [line.strip() for line in lines if any(
        actor in line for actor in ("Review    ", "Mensch    ")
    )]
    assert relevant == [
        "Runde 1  Review    decision: Kriterium widersprüchlich",
        "Runde 1  Mensch    correct",
        "Runde 2  Review    PASS",
    ]
    assert lines[-1].split()[0] == "Abschluss"


def test_history_names_bead_change_read_by_resume(
    monkeypatch, tmp_path, project,
):
    _agents(monkeypatch, [{}], [
        _core(event="decision", detail="Kriterium widersprüchlich"),
    ])
    start(tmp_path, profile(tmp_path, project))
    _bead_change(tmp_path, monkeypatch, "AC1 geändert")
    assert _continue(tmp_path, "--accept-beads", "new")["status"] == (
        "awaiting_input"
    )
    assert [line.strip() for line in _shown(tmp_path)
            if "Mensch" in line] == [
        "Runde 1  Mensch    Bead geändert: x-1",
    ]


@pytest.mark.parametrize("event", ["decision", "fix"])
def test_history_wraps_review_reason_the_human_decides_on(
    tmp_path, project, monkeypatch, event,
):
    reason = (
        "AC1 verlangt is_newer('1.10.0', '1.9.0') is True, die "
        "zweite Assertion in test_version.py das Gegenteil; AC2 "
        "verbietet, sie zu ändern."
    )
    _agents(monkeypatch, [{}, {}], [
        _core(event=event, detail=reason,
              requirement_ref="AC1" if event == "fix" else None),
        _core(),
    ])
    start(tmp_path, profile(tmp_path, project))
    lines = _shown(tmp_path)
    questions = _core()["answers"]
    index = next(i for i, line in enumerate(lines)
                 if f"Review    {event}" in line)
    shown = [lines[index]]
    for line in lines[index + 1:]:
        if (not line.startswith(" " * 10)
                or any(f"{name}:" in line for name in questions)):
            break
        shown.append(line)
    if event == "decision":
        assert len(shown) > 1
        assert " ".join(" ".join(shown).split()[4:]) == reason
    else:
        assert len(shown) == 1
        assert shown[0].endswith("…")
    assert all(len(line) <= WIDTH for line in lines)
