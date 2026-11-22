"""Arbeitsantworten im Review-Paket gelten für jeden Executor.

Der alte WorkReport-Vertrag (outcome/summary, Freitext und eingebettete
JSON-Blöcke) entfällt. Das Paket liest event/feedback als JSON-Objekt.
"""

import json
from types import SimpleNamespace

import pytest

from ki_dev.adapter.mock import MockAnswers
from ki_dev.flow.model import load_flow
from ki_dev.flow.review_flow import ReviewFlow
from ki_dev.flow_ops.review.answers import ReviewOps
from ki_dev.handoff.package import AnswerError
from tests.executor_specs import LOCAL
from tests.test_runner_dispatch import _answer
from tests.test_runner_dispatch_budget import Booked, _booked_runner


@pytest.fixture(params=["implement", "implement.correction"])
def work(request):
    ops = ReviewOps(ReviewFlow(load_flow("implement")))
    handoff = SimpleNamespace(state=request.param)
    return lambda raw: ops.read(None, handoff, raw)


@pytest.mark.parametrize("event", ["done", "blocked"])
def test_structured_answers(work, event):
    raw = json.dumps({"event": event, "feedback": "Ergebnis prüfen"})
    assert work(raw) == ({"feedback": "Ergebnis prüfen"}, event)


def test_empty_object_completes_without_keyword_detection(work):
    assert work("{}") == ({}, "done")
    assert work('{"feedback":"unmöglich; Zugriff fehlt"}') == (
        {"feedback": "unmöglich; Zugriff fehlt"}, "done",
    )


@pytest.mark.parametrize("raw", [
    "", "  ", "fertig", "Nutzt {a} intern.\nfertig",
    'Ich halte an.\n{"event":"blocked","feedback":"Grund"}',
    '```json\n{"event":"blocked","feedback":"Grund"}\n```',
    '{"event":"blocked","feedback":"Grund"}\nDanke.',
    '{"event":"unknown","feedback":"Grund"}',
    '{"event":null}', '{"event":[]}',
    '{"event":"blocked"}', '{"event":"blocked","feedback":null}',
    '{"event":"blocked","feedback":"  "}',
    '{"event":"blocked","feedback":42}',
    '{"event":"done","extra":true}',
    '{"summary":"ok"}', '{"outcome":"completed"}',
    '{"event":"blocked",', "[]",
])
def test_invalid_structured_answers_are_protocol_errors(work, raw):
    with pytest.raises(AnswerError):
        work(raw)


@pytest.mark.parametrize("feedback", [None, "Grund"])
def test_optional_feedback_preserves_only_present_text(work, feedback):
    expected = {} if feedback is None else {"feedback": feedback}
    assert work(json.dumps({"feedback": feedback})) == (
        expected, "done",
    )


def test_mock_remains_completed(tmp_path):
    worker = MockAnswers(LOCAL, [_answer("done")])
    review = MockAnswers(LOCAL, [_answer("PASS")])
    result = _booked_runner(tmp_path, {
        "worker": worker, "review": review,
    }).start({}, "implement")
    assert result["status"] == "finished"
    assert len(worker.prompts) == 1


@pytest.mark.parametrize("artifact", [
    {"update": {}}, {"event": None, "update": {}},
])
def test_stored_work_artifact_needs_event(tmp_path, artifact):
    """Ein Abgleich ohne Ereignis darf keinen Erfolg herstellen."""
    worker = Booked(error=KeyboardInterrupt())
    runner = _booked_runner(tmp_path, {"worker": worker})
    with pytest.raises(KeyboardInterrupt):
        runner.start({}, "implement")
    assert runner.resume()["status"] == "uncertain"
    before = runner.store.record_path.read_bytes()
    with pytest.raises(ValueError, match=r"turn.answer"):
        runner.reconcile(artifact)
    assert runner.store.record_path.read_bytes() == before
    assert not list((runner.store.run_dir / "calls").glob(
        "*-result.json"
    ))
