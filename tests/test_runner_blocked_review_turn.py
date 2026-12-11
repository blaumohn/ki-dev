"""Kantenübergaben enden mit der nächsten Executor-Antwort."""

import json

from ki_dev.adapter.mock import MockAnswers
from ki_dev.runner import cli
from tests.executor_specs import LOCAL
from tests.test_runner_cli_package import profile, writing_mock
from tests.test_runner_cli_package import project as project
from tests.test_runner_cli_resume import continued, start, store
from tests.test_runner_halt_hint import verdict

CORRECT = (
    '{"event":"correct","decision_text":"Weiter mit Variante B"}'
)


def _agents(monkeypatch, workers, reviews):
    writing_mock(monkeypatch)
    agents = {
        "worker": MockAnswers(LOCAL, [json.dumps(a) for a in workers]),
        "review": MockAnswers(LOCAL, [json.dumps(a) for a in reviews]),
    }
    monkeypatch.setattr(cli, "executors", lambda *_a, **_kw: agents)
    return agents


def _review_texts(tmp_path, agents):
    paths = sorted(
        (store(tmp_path).run_dir / "handoffs/turns").glob("*-review.md")
    )
    texts = [path.read_text() for path in paths]
    assert texts == agents["review"].prompts
    return texts


def test_review_after_blocked_uses_review_template(
    tmp_path, project, monkeypatch,
):
    agents = _agents(monkeypatch, [
        {"event": "blocked", "feedback": "Voraussetzung fehlt"}, {},
    ], [verdict("PASS")])
    initial = start(tmp_path, profile(tmp_path, project))
    assert initial["state"] == "implement.blocked"
    assert initial["status"] == "awaiting_input"

    _, result = continued(tmp_path, "--answer", CORRECT)
    assert result["status"] == "finished"
    assert "Setze den Auftrag fort;" in agents["worker"].prompts[1]
    text, = _review_texts(tmp_path, agents)
    assert "Schritt: review\n" in text
    assert "Rolle: Review-Agent" in text
    assert "Setze den Auftrag fort." not in text
    events = store(tmp_path).load_events()
    assert any(row["event"] == "checks_passed" for row in events)
    assert not any(row["event"] == "protocol_error" for row in events)


def test_review_after_correction_keeps_followup_template(
    tmp_path, project, monkeypatch,
):
    agents = _agents(
        monkeypatch, [{}, {}], [verdict("fix"), verdict("PASS")],
    )
    result = start(tmp_path, profile(tmp_path, project))
    assert result["status"] == "finished"
    initial, followup = _review_texts(tmp_path, agents)
    assert "Schritt: review\n" in initial
    assert "Empfänger: Review-Agent" in followup
    assert "Erneute Prüfung nach Korrekturen:" in followup
    assert "Empfänger: Umsetzer" not in followup
