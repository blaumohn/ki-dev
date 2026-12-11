"""Menschliche Fortsetzungen und Schreibhindernisse im Verlauf."""

import json
import sys
from types import SimpleNamespace

import pytest

from ki_dev.adapter.mock import MockAnswers
from ki_dev.deltas import ChangeMedium, VcsRef
from ki_dev.runner import beads_base, cli
from ki_dev.runner.history import _timeline
from ki_dev.runner.history_format import REASON_LINES, WIDTH, _human
from tests.executor_specs import LOCAL
from tests.test_review_findings import _core
from tests.test_runner_cli_package import invoke, profile, writing_mock
from tests.test_runner_cli_package import project as project_fixture
from tests.test_runner_cli_resume import start, store

CORRECT = (
    '{"event":"correct","decision_text":"Weiter mit Variante B"}'
)


@pytest.fixture
def project(tmp_path, monkeypatch):
    return project_fixture.__wrapped__(tmp_path, monkeypatch)


def _agents(monkeypatch, workers, reviews):
    writing_mock(monkeypatch)
    agents = {
        "worker": MockAnswers(LOCAL, [json.dumps(a) for a in workers]),
        "review": MockAnswers(LOCAL, [json.dumps(a) for a in reviews]),
    }
    monkeypatch.setattr(cli, "executors", lambda *_a, **_kw: agents)


def _bead_change(
    tmp_path, monkeypatch, summary="Kriterien", ref="new",
    *, issue_id="x-1",
):
    run_store = store(tmp_path)
    record = run_store.load_record()
    if isinstance(record["data"]["run_base"], str):
        record["data"]["run_base"] = {
            "git": {"medium": "git",
                    "value": record["data"]["run_base"]},
            "beads": {"medium": "beads", "value": "old"},
        }
    run_store.save_record(record)
    monkeypatch.setattr(
        beads_base, "capture_beads_ref", lambda _: VcsRef(
        ChangeMedium.BEADS, ref
    ))
    monkeypatch.setattr(beads_base, "build_beads_delta", lambda *_:
        SimpleNamespace(summary=summary, issues=(
            SimpleNamespace(issue_id=issue_id),
        )))


def _continue(tmp_path, *options):
    result = invoke(tmp_path, "resume", "r7", *options)
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout)


def _shown(tmp_path):
    result = invoke(tmp_path, "history", "r7")
    assert result.exit_code == 0, result.output
    return result.stdout.splitlines()


def test_review_decision_bead_change_and_following_verdicts(
    tmp_path, project, monkeypatch,
):
    _agents(monkeypatch, [{}, {}, {}], [
        _core(event="decision", detail="Kriterium widersprüchlich"),
        _core(event="fix", detail="Test anpassen",
              requirement_ref="AC1"),
        _core(),
    ])
    assert start(tmp_path, profile(tmp_path, project))["state"] == (
        "implement.decision"
    )
    _bead_change(tmp_path, monkeypatch)
    assert _continue(
        tmp_path, "--accept-beads", "new",
        "--answer", CORRECT,
    )["status"] == "finished"
    lines = _shown(tmp_path)
    relevant = [line.strip() for line in lines if any(
        text in line for text in ("Review    ", "Mensch    ")
    )]
    assert relevant == [
        "Runde 1  Review    decision: Kriterium widersprüchlich",
        "Runde 1  Mensch    correct; Bead geändert: x-1",
        "Runde 2  Review    fix (AC1): Test anpassen",
        "Runde 3  Review    PASS",
    ]
    data = store(tmp_path).load_record()["data"]
    assert data["resumptions"][0]["beads"] == "x-1"
    assert store(tmp_path).load_messages()[0]["beads"] == "x-1"


@pytest.mark.parametrize(("exit_code", "outcome"), [
    (0, "bestanden"), (1, "fehlgeschlagen"),
])
def test_history_shows_each_check_after_resume(
    tmp_path, project, exit_code, outcome,
):
    path = profile(tmp_path, project)
    path.write_text(path.read_text().replace(
        'executor = "mock"', 'executor = "inbox"', 1,
    ).replace("answers = ['{}', '{}']\n", "") + (
        '\n[[tests]]\nname = "regression"\n'
        f'argv = [{json.dumps(sys.executable)}, '
        f'"-c", "raise SystemExit({exit_code})"]\n'
    ))
    assert start(tmp_path, path)["status"] == "awaiting_input"
    assert _continue(
        tmp_path, "--answer",
        '{"event":"blocked","feedback":"Kriterium widersprüchlich"}',
    )["state"] == "implement.blocked"
    resumed = _continue(tmp_path, "--answer", CORRECT)
    assert resumed["state"] == "implement"
    (project / "result.txt").write_text("Ergebnis\n")
    result = _continue(tmp_path, "--answer", "{}")
    expected_state = "implement.correction" if exit_code else "finished"
    assert result["state"] == expected_state
    lines = _shown(tmp_path)
    assert [line.strip() for line in lines if "Tests" in line] == [
        "Runde 2  Tests     profile-unit bestanden",
        f"Runde 2  Tests     regression {outcome}",
    ]


@pytest.mark.parametrize("long", [False, True])
def test_blocked_reason_wraps_then_human_answers(
    tmp_path, project, monkeypatch, long,
):
    reason = "Voraussetzung fehlt"
    if long:
        reason += ": " + "Kriterium prüfen " * 30
    _agents(monkeypatch, [
        {"event": "blocked", "feedback": reason}, {},
    ], [_core()])
    assert start(tmp_path, profile(tmp_path, project))["state"] == (
        "implement.blocked"
    )
    before = _shown(tmp_path)
    index = next(i for i, line in enumerate(before)
                 if "Umsetzer  blocked:" in line)
    wrapped = before[index:-1]
    assert len(wrapped) == (REASON_LINES if long else 1)
    if long:
        assert wrapped[-1].endswith("…")
    else:
        assert wrapped == [f"  Runde 1  Umsetzer  blocked: {reason}"]
    assert all(len(line) <= WIDTH for line in before)
    assert not any("(implementer)hold" in line for line in before)
    assert _continue(tmp_path, "--answer", CORRECT)[
        "status"
    ] == "finished"
    lines = _shown(tmp_path)
    human = [line for line in lines if "Mensch" in line]
    assert human == ["  Runde 1  Mensch    correct"]
    assert lines.index(human[0]) == index + len(wrapped)
    assert next(i for i, line in enumerate(lines)
                if "Review    PASS" in line) > lines.index(human[0])


def test_each_resumption_follows_its_halt_without_a_round_counter(
    tmp_path, project, monkeypatch,
):
    _agents(monkeypatch, [{}, {}, {}], [
        _core(event="decision", detail="Erste Frage"),
        _core(event="decision", detail="Zweite Frage"), _core(),
    ])
    start(tmp_path, profile(tmp_path, project))
    _bead_change(tmp_path, monkeypatch, "Erste Klärung")
    assert _continue(
        tmp_path, "--answer", CORRECT,
        "--accept-beads", "new",
    )["state"] == "implement.decision"
    _bead_change(tmp_path, monkeypatch, "Zweite Klärung", ref="newer")
    assert _continue(
        tmp_path, "--answer", CORRECT,
        "--accept-beads", "newer",
    )["status"] == "finished"
    relevant = [line.strip() for line in _shown(tmp_path) if any(
        text in line for text in ("Review    ", "Mensch    ")
    )]
    assert relevant == [
        "Runde 1  Review    decision: Erste Frage",
        "Runde 1  Mensch    correct; Bead geändert: x-1",
        "Runde 2  Review    decision: Zweite Frage",
        "Runde 2  Mensch    correct; Bead geändert: x-1",
        "Runde 3  Review    PASS",
    ]


def test_accepting_blocked_halt_shows_one_answer_before_completion(
    tmp_path, project, monkeypatch,
):
    _agents(monkeypatch, [
        {"event": "blocked", "feedback": "Quelle fehlt"},
    ], [])
    start(tmp_path, profile(tmp_path, project))
    assert _continue(tmp_path, "--answer", '{"event":"accept"}')[
        "status"
    ] == "finished"
    lines = _shown(tmp_path)
    human = "  Runde 1  Mensch    accept"
    assert lines.count(human) == 1
    assert lines[lines.index(human) - 1] == (
        "  Runde 1  Umsetzer  blocked: Quelle fehlt"
    )
    assert "Abschluss" in lines[lines.index(human) + 1]


def test_resumption_without_answer_or_changes_has_no_human_line(
    tmp_path, project, monkeypatch,
):
    _agents(monkeypatch, [{}, {}], [
        _core(event="decision", detail="Frage"), _core(),
    ])
    path = profile(tmp_path, project)
    start(tmp_path, path)
    assert _continue(tmp_path, "--profile", str(path))["status"] == (
        "awaiting_input"
    )
    assert not any("Mensch" in line for line in _shown(tmp_path))


def test_bead_only_resumption_is_persisted_and_shown(
    tmp_path, project, monkeypatch,
):
    _agents(monkeypatch, [{}], [
        _core(event="decision", detail="Frage"),
    ])
    start(tmp_path, profile(tmp_path, project))
    _bead_change(tmp_path, monkeypatch)
    assert _continue(tmp_path, "--accept-beads", "new")["status"] == (
        "awaiting_input"
    )
    assert [line for line in _shown(tmp_path) if "Mensch" in line] == [
        "  Runde 1  Mensch    Bead geändert: x-1",
    ]
    assert store(tmp_path).load_record()["data"]["resumptions"][0][
        "beads"
    ] == "x-1"


def test_limit_changes_without_answer_are_shown(
    tmp_path, project, monkeypatch,
):
    _agents(monkeypatch, [{}], [
        _core(event="decision", detail="Frage"),
    ])
    path = profile(tmp_path, project)
    start(tmp_path, path)
    path.write_text(path.read_text().replace(
        "max_agent_calls = 6", "max_agent_calls = 10"
    ))
    _continue(tmp_path, "--profile", str(path))
    assert [line for line in _shown(tmp_path) if "Mensch" in line] == [
        "  Runde 1  Mensch    limits.run.max_agent_calls 6 → 10",
    ]


@pytest.mark.parametrize("answer", [
    "Zwischenstand im Arbeitsbaum", '{"feedback":"Zwischenstand"}',
])
def test_technical_halt_answer_without_event_keeps_its_text(answer):
    assert _human({"answer": answer}) == (answer, None)


@pytest.mark.parametrize("value", [
    "-1", "NaN", "true", "null", "[]", "{}", '""', '" "',
])
def test_technical_halt_keeps_non_event_answer_in_history(
    tmp_path, project, monkeypatch, value,
):
    writing_mock(monkeypatch, metered=True)
    path = profile(tmp_path, project, bound=1)
    assert start(tmp_path, path)["status"] == "stopped"
    answer = '{"event":' + value + '}'
    path.write_text(path.read_text().replace(
        "max_agent_calls = 1", "max_agent_calls = 10"
    ))
    assert _continue(
        tmp_path, "--profile", str(path), "--answer", answer,
    )["status"] == "finished"
    assert [line for line in _shown(tmp_path) if "Mensch" in line] == [
        "  Runde 1  Mensch    " + answer + (
            "; limits.run.max_agent_calls 1 → 10"
        ),
    ]


EARLY, LATE = "2026-11-23T10:00:00+00:00", "2026-11-23T10:00:01+00:00"


def test_resumption_is_placed_by_log_position_not_by_clock():
    """Eine zurückgestellte Uhr (Container, VM) ändert den Verlauf
    nicht: Die Fortsetzung steht hinter der Kante, nach der sie kam."""
    events = [{"line": 1, "ts": LATE}, {"line": 2, "ts": EARLY}]
    data = {"resumptions": [{"ts": LATE, "after_line": 1}]}
    assert [
        (kind, row.get("line")) for kind, row in _timeline(events, data)
    ] == [("event", 1), ("resume", None), ("event", 2)]


def test_run_without_log_position_is_ordered_by_time():
    """Läufe vor dieser Angabe ordnet weiter der Zeitpunkt."""
    events = [{"line": 1, "ts": EARLY}, {"line": 2, "ts": LATE}]
    data = {"resumptions": [{"ts": LATE}]}
    assert [kind for kind, _ in _timeline(events, data)] == [
        "event", "event", "resume",
    ]
