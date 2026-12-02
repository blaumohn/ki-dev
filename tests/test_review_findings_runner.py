"""Prüffragen und Befunde über Dispatch und PackageRunner."""

import json
from dataclasses import replace

from ki_dev.adapter.mock import MockAnswers
from ki_dev.handoff.package import Call
from ki_dev.handoff.turn import hand_over
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.context.turn_input import TurnInput
from ki_dev.run_store import RunStore
from ki_dev.runner.dispatch import Dispatch
from ki_dev.runner.history import run_history
from ki_dev.runner.history_format import WIDTH
from tests.executor_specs import LOCAL
from tests.test_package_runner import review_runner
from tests.test_review_findings import IMPLEMENT, OPS, REVIEW, _core
from tests.turn_helpers import TEST_CHECKS


def _runner(tmp_path, answers):
    reviewer = MockAnswers(LOCAL, [json.dumps(a) for a in answers])
    worker = MockAnswers(LOCAL, ["{}", "{}"])
    call = Call(BeadInput(
        id="x-1", title="T", description="D", design="E",
        acceptance_criteria="1. K\n2. [error] Fehlerfall",
    ), checks=())

    def render(handoff):
        operation = IMPLEMENT.state(handoff.state).operations[0]
        turn = operation.turn
        # Dieser Test prüft die Prüffragen, ohne Leitlinienauswahl.
        turn = replace(turn, context=tuple(
            name for name in turn.context if name != "guidelines"
        ))
        subject = OPS.subject(
            TurnInput(
                call.issue, IMPLEMENT, handoff.state, relay=True,
                subagents_locked=False,
                checks=TEST_CHECKS,
            ),
            handoff.data, (),
        )
        return hand_over(IMPLEMENT, turn, subject)

    store = RunStore(tmp_path, "review")
    dispatch = Dispatch(
        IMPLEMENT, {"worker": worker, "review": reviewer},
        render=render,
        read=lambda h, raw: OPS.read(call, h, raw),
        workdir=tmp_path, store=store,
        output_schemas=OPS.output_schemas,
    )
    return review_runner(tmp_path, dispatch), reviewer


def test_prompt_names_each_question_and_the_answer_form(tmp_path):
    run, reviewer = _runner(tmp_path, [_core()])
    assert run.start({})["status"] == "finished"
    (prompt,) = reviewer.prompts
    for name, text in IMPLEMENT.review_questions.items():
        assert f"- {name}: {text}" in prompt
        assert f'"{name}":' in prompt
    assert '"answers"' in prompt
    assert '"observations"' in prompt


def test_fix_with_ac2_routes_to_correction_then_pass(tmp_path):
    finding = _core(
        event="fix", detail="Fehlerfall fehlt", requirement_ref="AC2",
    )
    run, reviewer = _runner(tmp_path, [finding, _core()])
    result = run.start({})
    assert result["status"] == "finished"
    edges = [(row["state"], row["event"], row["target"])
             for row in run.store.load_events()
             if row["region"] == "ablauf"]
    assert (REVIEW, "fix", "implement.correction") in edges
    assert ("implement.correction", "done",
            "implement.preflight") in edges
    shown = "\n".join(run_history(run.store))
    assert "fix (AC2): Fehlerfall fehlt" in shown
    assert len(reviewer.prompts) == 2


def test_history_shows_observations_completely_under_review(tmp_path):
    long = "limit_reasons lässt NaN durch: " + "sehr lang " * 30
    run, _ = _runner(tmp_path, [_core(
        observations=[long, "AgentSession ungetestet"],
    )])
    run.start({})
    lines = run_history(run.store)
    shown = " ".join(" ".join(lines).split())
    assert " ".join(long.split()) in shown
    assert "…" not in shown
    assert "Beobachtung: AgentSession ungetestet" in shown
    assert shown.index("Review") < shown.index("Beobachtung:")
    assert all(len(line) <= WIDTH for line in lines)


def test_history_shows_each_answer_completely(tmp_path):
    finding = "negatives cost_usd wirft statt zu halten " * 8
    answers = {**_core()["answers"], "invalid_input": finding}
    run, _ = _runner(tmp_path, [_core(answers=answers)])
    run.start({})
    lines = run_history(run.store)
    shown = " ".join(" ".join(lines).split())
    assert f"invalid_input: {' '.join(finding.split())}" in shown
    for name in IMPLEMENT.review_questions:
        assert f"{name}:" in shown
    assert "…" not in shown
    assert all(len(line) <= WIDTH for line in lines)


def test_history_of_a_review_before_the_fields_shows_none(tmp_path):
    def turns(handoff):
        if handoff.state == REVIEW:
            return {"event": "PASS", "update": {"verdict": {
                "event": "PASS", "detail": "", "requirement_ref": None,
            }}}
        return {"event": "done", "update": {}}

    run = review_runner(tmp_path, turns)
    run.start({})
    lines = run_history(run.store)
    assert sum("Review" in line for line in lines) == 1
    assert not any("Beobachtung:" in line for line in lines)
    assert not any("invalid_input:" in line for line in lines)
