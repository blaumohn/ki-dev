"""Übergabe nach einer nachgereichten Review-Antwort."""

import json

import pytest

from tests.test_runner_cli_package import profile, writing_mock
from tests.test_runner_cli_package import project as project_fixture
from tests.test_runner_cli_resume import continued, start, store
from tests.test_runner_halt_hint import verdict


@pytest.fixture
def project(tmp_path, monkeypatch):
    return project_fixture.__wrapped__(tmp_path, monkeypatch)


def test_answered_review_sends_correction_to_worker(
    tmp_path, project, monkeypatch
):
    calls = writing_mock(monkeypatch)
    path = profile(tmp_path, project)
    source = path.read_text().replace(
        '[review]\nexecutor = "mock"', '[review]\nexecutor = "inbox"'
    )
    begin = source.index("answers = ", source.index("[review]"))
    end = source.index("\n", begin)
    path.write_text(source[:begin] + source[end:])
    assert start(tmp_path, path)["state"] == "implement.review"
    _, result = continued(tmp_path, "--answer", json.dumps(verdict()))
    assert result["state"] == "implement.review"
    assert result["status"] == "awaiting_input"
    assert len(calls) == 2
    assert "Empfänger: Umsetzer" in calls[1].prompt
    assert "Empfänger: Review-Agent" not in calls[1].prompt
    directory = store(tmp_path).run_dir / "handoffs/turns"
    texts = sorted(directory.glob("*.md"))
    for text in texts:
        content = text.read_text()
        if "-worker" in text.name:
            assert "Empfänger: Review-Agent" not in content
        elif "-review" in text.name:
            assert "Empfänger: Umsetzer" not in content
