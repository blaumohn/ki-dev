"""Korrekturübergabe nach Review und menschlicher Entscheidung."""

import pytest

from tests.test_implement_decisions import _prompts
from tests.test_review_findings import _core
from tests.test_runner_cli_package import profile
from tests.test_runner_cli_package import project as project_fixture
from tests.test_runner_cli_resume import start, store
from tests.test_runner_history_human import _agents, _continue

CORRECT = (
    '{"event":"correct","decision_text":"Weiter mit Variante B"}'
)


@pytest.fixture
def project(tmp_path, monkeypatch):
    return project_fixture.__wrapped__(tmp_path, monkeypatch)


@pytest.mark.parametrize("event", ["decision", "fix"])
def test_correction_handoff_after_review(
    tmp_path, project, monkeypatch, event,
):
    _agents(monkeypatch, [{}, {}], [
        _core(event=event, detail="Konkreter Review-Befund",
              requirement_ref="AC1" if event == "fix" else None),
        _core(),
    ])
    result = start(tmp_path, profile(tmp_path, project))
    if event == "decision":
        assert result["state"] == "implement.decision"
        assert _continue(tmp_path)["status"] == "awaiting_input"
        assert store(tmp_path).load_record()["state"] == (
            "implement.decision"
        )
        assert len(_prompts(tmp_path, "worker")) == 1
        result = _continue(tmp_path, "--answer", CORRECT)
    assert result["status"] == "finished"
    prompt = _prompts(tmp_path, "worker")[1]
    assert "Konkreter Review-Befund" in prompt
    assert "steht im Bead" not in prompt
    decision = "Entscheidung des Menschen:\n| Weiter mit Variante B"
    assert (decision in prompt) == (event == "decision")
