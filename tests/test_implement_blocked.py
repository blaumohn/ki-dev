"""Schreibblockaden halten vor Vorlauf und Review zur Entscheidung."""

import ast
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from jsonschema import Draft202012Validator

from ki_dev.adapter.mock import MockAnswers
from ki_dev.flow.binding import OperationSpec
from ki_dev.flow.model import (
    load_flow,
    parse_flow,
    read_raw,
    with_pattern_catalog,
)
from ki_dev.flow.pattern import expand
from ki_dev.flow.review_flow import ReviewFlow
from ki_dev.flow_ops.review.answers import ReviewOps
from ki_dev.handoff.package import AnswerError
from ki_dev.handoff.rendering import Rendering
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.context.guidelines import GuidelineSection
from ki_dev.run_store import RunStore
from ki_dev.runner.bound import BoundOperations
from ki_dev.runner.dispatch import Dispatch
from ki_dev.runner.package import PackageRunner
from tests.executor_specs import LOCAL
from tests.finalize_helpers import finalization_catalog
from tests.handoff_fixtures import bd as bd
from tests.source_helpers import TRANSCRIPTS, verbatim_sources
from tests.test_runner_dispatch import Inbox
from tests.turn_helpers import TEST_CHECKS, project_turn

CORRECT = (
    '{"event":"correct","decision_text":"Weiter mit Variante B"}'
)

SRC = Path(__file__).resolve().parents[1] / "src/ki_dev"
BLOCKED = {"event": "blocked", "feedback": "Voraussetzung fehlt"}


def make_run(tmp_path, answer, *, phase="implement", changed=False):
    flow = load_flow(phase)
    ops = ReviewOps(ReviewFlow(flow))
    checked = []

    def checks(*_args):
        checked.append(True)
        pytest.fail("Blockade darf keinen Vorlauf starten")

    worker = MockAnswers(LOCAL, [json.dumps(answer)] * 3)
    if changed:
        original = worker.ask

        def ask(request):
            (tmp_path / "changed.txt").write_text("Geändert\n")
            return original(request)

        worker.ask = ask
    reviewer = MockAnswers(LOCAL, [])
    inbox = Inbox()
    store = RunStore(tmp_path / "runs", "blocked")
    issue = BeadInput(
        id="x-1", title="Auftrag", description="Beschreibung",
        design="Entwurf",
        acceptance_criteria="1. Ergebnis\n2. [error] Fehlerfall",
        source_refs=["quelle.md#L1"],
        model_tier="mittel",
    )
    rendering = Rendering(
        lambda: issue, flow, ops,
        lambda _turn, _issue: (
            GuidelineSection("test", "common", "Regel"),
        ),
        checks=TEST_CHECKS,
        resolve_sources=verbatim_sources,
    )
    dispatch = Dispatch(
        flow,
        {"worker": worker, "review": reviewer, None: inbox},
        render=lambda h: rendering.text(
            h.state, h.data, h.path, h.attempt,
            guards=h.guards, relay=True, subagents_locked=False,
            transcripts=TRANSCRIPTS,
        ),
        read=lambda h, raw: ops.read(
            SimpleNamespace(issue=issue), h, raw
        ),
        workdir=tmp_path,
        store=store,
    )
    spec = OperationSpec(checks, {"type": "array"}, {"type": "object"})
    specs = {
        **finalization_catalog(),
        "checks.preflight": spec,
        "checks.final": spec,
    }
    run = PackageRunner(
        flow,
        BoundOperations(flow.bindings, specs),
        store,
        model=ops.model,
        turns=dispatch,
    )
    return run, worker, reviewer, checked, inbox


@pytest.mark.parametrize(
    "phase", ["implement", "graph", "map", "materialize"]
)
@pytest.mark.parametrize("correction", [False, True])
@pytest.mark.parametrize("changed", [False, True])
def test_blocked_halts_before_checks_and_review(
    tmp_path,
    phase,
    correction,
    changed,
):
    run, worker, reviewer, checked, inbox = make_run(
        tmp_path,
        BLOCKED,
        phase=phase,
        changed=changed,
    )
    state = f"{phase}.correction" if correction else phase
    data = ({"verdict": {"event": "fix", "detail": "Befund",
                          "requirement_ref": "AC1"}}
            if correction else {})
    result = run.start(data, state)
    assert (result["status"], result["state"]) == (
        "awaiting_input",
        f"{phase}.blocked",
    )
    assert result["data"]["feedback"] == BLOCKED["feedback"]
    assert [t.event for t in result["path"] if t.event != "hold"] == [
        "blocked"
    ]
    assert len(worker.prompts) == 1
    assert reviewer.prompts == checked == []
    assert len(inbox.prompts) == 1
    assert "Voraussetzung fehlt" in inbox.prompts[0]
    assert (tmp_path / "changed.txt").exists() == changed
    # Wiederaufnahme startet keinen weiteren Schreiber.
    assert run.resume()["state"] == f"{phase}.blocked"
    assert "Voraussetzung fehlt" in inbox.prompts[-1]
    assert "Entscheidung erforderlich" in inbox.prompts[-1]
    assert len(worker.prompts) == 1


@pytest.mark.parametrize(
    "answer",
    [
        {"event": "blocked"},
        {"event": "blocked", "feedback": ""},
        {"event": "blocked", "feedback": " \n\t"},
        {"event": "blocked", "feedback": None},
        {"event": "blocked", "feedback": 7},
        {"event": "PASS"},
    ],
)
@pytest.mark.parametrize("state", ["implement", "implement.correction"])
def test_invalid_write_event_is_protocol_halt(tmp_path, answer, state):
    run, _, reviewer, checked, _ = make_run(tmp_path, answer)
    result = run.start(
        {"verdict": {"event": "fix", "detail": "Befund",
                     "requirement_ref": "AC1"}},
        state, limits={"run": {"protocol_attempts": 1}}
    )
    assert result["status"] == "stopped"
    assert result["state"] == state
    assert "Protokollfehler" in result["reason"]
    assert all(t.event == "hold" for t in result["path"])
    assert reviewer.prompts == checked == []


@pytest.mark.parametrize(
    ("answer", "update"),
    [
        ({}, {"feedback": None, "decision_text": None}),
        (
            {"feedback": "Hinweis"},
            {"feedback": "Hinweis", "decision_text": None},
        ),
    ],
)
def test_implicit_done_stays_compatible(answer, update):
    ops = ReviewOps(ReviewFlow(load_flow("implement")))
    assert ops.read(
        None, SimpleNamespace(state="implement"), json.dumps(answer)
    ) == (update, "done")


def test_write_rules_and_outgoing_events_come_from_flow_data():
    raw = expand(with_pattern_catalog(read_raw("graph")), "graph")
    raw["write_event"]["waiting"] = raw["write_event"].pop("blocked")
    for edge in raw["transition"]:
        if edge["event"] == "blocked":
            edge["event"] = "waiting"
    raw["vocabulary"]["events"].remove("blocked")
    raw["vocabulary"]["events"].append("waiting")
    for kind in ("write", "correction"):
        raw["required"][kind] = ["done", "waiting"]
    ops = ReviewOps(ReviewFlow(parse_flow(raw)))
    handoff = SimpleNamespace(state="graph")
    assert ops.read(
        None, handoff, '{"event":"waiting","feedback":"x"}'
    ) == (
        {"feedback": "x", "decision_text": None},
        "waiting",
    )
    schema = Draft202012Validator(ops.output_schemas["graph"])
    assert schema.is_valid({"event": "waiting", "feedback": "x"})
    assert schema.is_valid({"event": "waiting", "feedback": None})
    with pytest.raises(AnswerError, match="feedback"):
        ops.read(None, handoff, '{"event":"waiting","feedback":null}')
    assert not schema.is_valid(BLOCKED)


@pytest.mark.parametrize(
    "phase", ["implement", "graph", "map", "materialize"]
)
@pytest.mark.parametrize("correction", [False, True])
def test_projection_renders_decision_without_review_verdict(
    bd, phase, correction
):
    state = f"{phase}.correction" if correction else phase
    result = project_turn(phase, state, ((state, json.dumps(BLOCKED)),))
    assert result.exit_code == 0, result.text
    assert "Empfänger: Mensch" in result.text
    assert "Voraussetzung fehlt" in result.text
    assert f"{phase}.blocked" in result.text
    assert "accept" in result.text and "correct" in result.text


def test_patterns_remain_small_and_ops_do_not_name_the_event():
    for path in (SRC / "flow/patterns").glob("*.toml"):
        assert len(path.read_text().splitlines()) <= 400, path
    for path in (SRC / "flow_ops").rglob("*.py"):
        literals = [
            node.value
            for node in ast.walk(ast.parse(path.read_text()))
            if isinstance(node, ast.Constant)
            and isinstance(node.value, str)
        ]
        assert not any("blocked" in value for value in literals), path


@pytest.mark.parametrize(
    "phase", ["implement", "graph", "map", "materialize"]
)
@pytest.mark.parametrize("event", ["accept", "correct"])
@pytest.mark.parametrize("attempt_limit", [1, 12])
def test_blockade_answers_finish_or_resume_writing(
    tmp_path, phase, event, attempt_limit,
):
    run, worker, reviewer, checked, inbox = make_run(
        tmp_path, BLOCKED, phase=phase,
    )
    first = run.start({}, limits={"flow": {
        "worker_attempts": attempt_limit,
    }})
    inbox.answers[first["attempt"]] = (
        CORRECT if event == "correct" else json.dumps({"event": event})
    )
    run.turns.executors["worker"] = Inbox()
    result = run.resume()
    expected = "finished" if event == "accept" else phase
    assert result["state"] == expected
    assert result["status"] == (
        "finished" if event == "accept" else "awaiting_input"
    )
    assert "integration" not in result["data"]
    assert reviewer.prompts == checked == []
    assert len(worker.prompts) == 1
    if event == "correct":
        assert result["data"]["rounds"] == first["data"]["rounds"] + 1
        assert (result["data"]["attempts"]
                == first["data"]["attempts"] + 1)


def test_blockade_has_no_source_event():
    ops = ReviewOps(ReviewFlow(load_flow("implement")))
    schema = ops.output_schemas["implement.blocked"]
    events = schema["properties"]["event"]["enum"]
    assert events == ["accept", "correct"]
    with pytest.raises(AnswerError, match="event: enum"):
        ops.read(None, SimpleNamespace(state="implement.blocked"),
                 '{"event":"source"}')


@pytest.mark.parametrize(
    "rule", [None, 7, {}, {"feedback": "optional"}]
)
def test_invalid_write_event_rule_fails_at_loading(rule):
    from ki_dev.flow.model import FlowError

    raw = expand(with_pattern_catalog(read_raw("graph")), "graph")
    raw["write_event"]["blocked"] = rule
    with pytest.raises(FlowError, match=r"write_event.blocked"):
        parse_flow(raw)


def test_unknown_write_event_rule_fails_at_loading():
    from ki_dev.flow.model import FlowError

    raw = expand(with_pattern_catalog(read_raw("graph")), "graph")
    raw["write_event"]["typo"] = {"feedback": "required"}
    with pytest.raises(FlowError, match=r"write_event.typo"):
        parse_flow(raw)


@pytest.mark.parametrize(
    "phase", ["implement", "graph", "map", "materialize"]
)
@pytest.mark.parametrize("correction", [False, True])
def test_new_runner_resumes_blockade_and_returns_to_write(
    tmp_path, phase, correction,
):
    run, _, _, _, _ = make_run(tmp_path, BLOCKED, phase=phase)
    start = f"{phase}.correction" if correction else phase
    first = run.start(
        {"verdict": {"event": "fix", "detail": "Befund",
                     "requirement_ref": "AC1"}} if correction else {},
        start,
    )
    assert first["state"] == f"{phase}.blocked"
    resumed, worker, review, checked, inbox = make_run(
        tmp_path, BLOCKED, phase=phase,
    )
    waiting = resumed.resume()
    assert waiting["status"] == "awaiting_input"
    assert waiting["state"] == f"{phase}.blocked"
    assert "Voraussetzung fehlt" in inbox.prompts[-1]
    assert ("verdict" in waiting["data"]) == correction
    inbox.answers[waiting["attempt"]] = CORRECT
    correction_inbox = Inbox()
    resumed.turns.executors["worker"] = correction_inbox
    result = resumed.resume()
    assert result["status"] == "awaiting_input"
    assert result["state"] == phase
    prompt = correction_inbox.prompts[-1]
    assert "Weiter mit Variante B" in prompt
    assert "steht im Bead" not in prompt
    assert "Empfänger und Befundkontext" in correction_inbox.prompts[-1]
    assert "Voraussetzung fehlt" not in prompt
    assert ("verdict" in result["data"]) == correction
    again, worker, review, checked, _ = make_run(
        tmp_path, BLOCKED, phase=phase,
    )
    again.turns.executors["worker"] = correction_inbox
    pending = again.resume()
    assert pending["state"] == phase
    correction_inbox.answers[pending["attempt"]] = json.dumps(BLOCKED)
    returned = again.resume()
    assert returned["state"] == f"{phase}.blocked"
    assert returned["status"] == "awaiting_input"
    assert ("verdict" in returned["data"]) == correction
    assert worker.prompts == review.prompts == checked == []


@pytest.mark.parametrize(
    "phase", ["implement", "graph", "map", "materialize"]
)
@pytest.mark.parametrize("event", ["fix", "decision"])
def test_review_verdict_survives_resume_and_human_correction(
    tmp_path, phase, event,
):
    run, _, _, _, _ = make_run(tmp_path, BLOCKED, phase=phase)
    verdict = {"event": event, "detail": "Konkreter Review-Befund",
               "requirement_ref": "AC1" if event == "fix" else None}
    answer = dict(verdict)
    if run.flow.review_questions:
        answer.update(answers=dict.fromkeys(
            run.flow.review_questions, "geprüft"), observations=[])
    run.turns.executors["review"] = MockAnswers(
        LOCAL, [json.dumps(answer)]
    )
    run.turns.executors["worker"] = Inbox()
    first = run.start({"facts": ["full_checks"], "report": None},
                      f"{phase}.review")
    assert first["status"] == "awaiting_input"
    resumed, _, review, checked, inbox = make_run(
        tmp_path, BLOCKED, phase=phase,
    )
    worker = Inbox()
    resumed.turns.executors["worker"] = worker
    waiting = resumed.resume()
    if event == "decision":
        assert "Konkreter Review-Befund" in inbox.prompts[-1]
        inbox.answers[waiting["attempt"]] = CORRECT
        waiting = resumed.resume()
    assert waiting["state"] == f"{phase}.correction"
    assert waiting["data"]["verdict"] == verdict
    assert "Konkreter Review-Befund" in worker.prompts[-1]
    assert str(verdict["requirement_ref"]) in worker.prompts[-1]
    assert review.prompts == checked == []
