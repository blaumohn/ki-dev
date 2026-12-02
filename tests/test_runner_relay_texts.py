"""Im echten Runner gehen die Texte an den Boten nur an den Boten."""

import pytest

from tests.inbox_review import review_handoffs, review_via_inbox
from tests.test_runner_cli_package import profile, writing_mock
from tests.test_runner_cli_package import project as project_fixture
from tests.test_runner_cli_resume import start

NEXT_STEPS = "Hinweis für den Menschen: Zustand "
HUMAN_NOTE = "Empfänger und Befundkontext verantwortest du"
RELAY_SENTENCE = "Der Mensch gibt es als Antwort dieses Zustands"


@pytest.fixture
def project(tmp_path, monkeypatch):
    return project_fixture.__wrapped__(tmp_path, monkeypatch)


def test_mock_worker_gets_no_text_for_the_messenger_inbox_review_does(
    tmp_path, project, monkeypatch
):
    calls = writing_mock(monkeypatch)
    path = profile(tmp_path, project)
    review_via_inbox(path)
    assert start(tmp_path, path)["state"] == "implement.review"
    assert len(calls) == 1
    worker = calls[0].prompt
    assert "Schritt: implement" in worker
    assert "Zum Schluss genau ein JSON-Objekt" in worker
    for forbidden in (NEXT_STEPS, "Folgeschritte", HUMAN_NOTE,
                      RELAY_SENTENCE):
        assert forbidden not in worker
    (review,) = review_handoffs(tmp_path)
    assert NEXT_STEPS in review
