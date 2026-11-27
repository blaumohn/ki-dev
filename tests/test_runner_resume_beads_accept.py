"""Angenommene Beads-Änderungen im menschlichen Verlauf."""

import json
from types import SimpleNamespace

import pytest

from ki_dev.deltas import ChangeMedium, VcsRef
from ki_dev.flow.model import load_flow
from ki_dev.runner import beads_base
from tests.test_runner_cli_package import invoke, profile, writing_mock
from tests.test_runner_cli_package import project as project_fixture
from tests.test_runner_cli_resume import (
    continued,
    start,
    store,
)


@pytest.fixture
def project(tmp_path, monkeypatch):
    return project_fixture.__wrapped__(tmp_path, monkeypatch)


def test_accepted_beads_history_and_unaccepted_diagnostic(
    tmp_path, project, monkeypatch,
):
    writing_mock(monkeypatch)
    verdict = {
        "event": "fix", "detail": "Test ergänzen",
        "requirement_ref": "AC1", "observations": [],
        "answers": dict.fromkeys(
            load_flow("implement").review_questions, "geprüft"
        ),
    }
    path = profile(tmp_path, project, review=[verdict])
    path.write_text(path.read_text() + (
        '\n[flow_limits]\nworker_attempts=1\n'
    ))
    assert start(tmp_path, path)["status"] == "paused_interactive"
    record = store(tmp_path).load_record()
    record["data"]["run_base"] = {
        "git": {"medium": "git", "value": "head"},
        "beads": {"medium": "beads", "value": "oldhash"},
    }
    store(tmp_path).save_record(record)
    summary = "📊 Changes from oldhash to newhash"
    monkeypatch.setattr(
        beads_base, "capture_beads_ref", lambda _: VcsRef(
        ChangeMedium.BEADS, "newhash"
    ))
    monkeypatch.setattr(beads_base, "build_beads_delta", lambda *_:
        SimpleNamespace(summary=summary, issues=(
            SimpleNamespace(issue_id="x-1"),
        )))
    answer = '{"event":"answer"}'
    rejected = invoke(tmp_path, "resume", "r7", "--answer", answer)
    assert rejected.exit_code == 2
    assert summary in rejected.output
    assert "--accept-beads newhash" in rejected.output

    continued(tmp_path, "--answer", answer, "--accept-beads", "newhash")
    history = invoke(tmp_path, "history", "r7")
    assert history.exit_code == 0, history.output
    assert "answer; Bead geändert: x-1" in history.output
    assert "📊" not in history.output
    assert "newhash" not in history.output
    proof = (store(tmp_path).run_dir / "handoff"
             / "beads-accepted-newhash.json")
    assert json.loads(proof.read_text())["summary"] == summary
