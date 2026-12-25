"""Fragen eines Halts als Daten: Deklaration, Status, Antwort."""

import hashlib
import json
from dataclasses import asdict, replace

import pytest

from ki_dev.flow.binding import BindingError, validate
from ki_dev.flow.contract import State
from ki_dev.flow.model import (
    FlowError,
    load_flow,
    load_flow_file,
    parse_flow,
)
from ki_dev.handoff.package import AnswerError, Call, load_package_ops
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.runner.digest import flow_digest
from ki_dev.runner.halt_questions import (
    QUESTIONS_SCHEMA,
    check_answers,
    halt_questions,
)
from ki_dev.runner.handoff import Handoff
from ki_dev.runner.protocol import RUN_DOC
from tests.halt_question_package import (
    ANSWERS,
    FLOW_TEXT,
    HALT,
    QUESTIONS,
    SECRET,
    ask_package,
    ask_resume,
    ask_start,
    ask_status,
    run_files,
    saved,
)
from tests.test_flow_package_external import (  # noqa: F401
    FLOW,
    external_package,
)

STATE = State("ask", "work", halt_questions={"input": "points"})


def test_questions_reach_status_and_answers_the_function(
    external_package, tmp_path, capsys,  # noqa: F811
):
    ask_package(external_package)
    status = ask_start(tmp_path, capsys)
    assert (status["status"], status["state"]) == (
        "awaiting_input", "ask",
    )
    assert status["questions"] == QUESTIONS
    assert status["unanswered"] == "Bleibt offen."
    assert status["answers"] == ["accept", "again"]
    assert "questions_error" not in status
    ask_resume(tmp_path, capsys, "accept", answers=ANSWERS)
    assert saved(tmp_path) == {"answers": ANSWERS}
    status = ask_status(tmp_path, capsys)
    assert status["state"] == "confirm"
    assert "questions" not in status
    # Der zweite Halt ohne answers erbt die Liste des ersten nicht.
    ask_resume(tmp_path, capsys, "more")
    assert ask_status(tmp_path, capsys)["questions"] == QUESTIONS
    ask_resume(tmp_path, capsys, "again")
    assert saved(tmp_path) == {"answers": []}


@pytest.mark.parametrize("event", ["accept", "again"])
def test_every_event_is_accepted_without_answers(
    external_package, tmp_path, capsys, event,  # noqa: F811
):
    ask_package(external_package, flow=FLOW_TEXT.replace(
        ', unanswered = "Bleibt offen."', ""
    ))
    assert "unanswered" not in ask_start(tmp_path, capsys)
    ask_resume(tmp_path, capsys, event)
    assert saved(tmp_path) == {"answers": []}


@pytest.mark.parametrize("own", [False, True], ids=["added", "own"])
def test_bad_answers_leave_the_run_unchanged(
    external_package, tmp_path, capsys, own,  # noqa: F811
):
    schema = "answer_schema = { properties = { answers = {} } }\n"
    ask_package(external_package, flow=FLOW_TEXT.replace(
        HALT, HALT + schema * own
    ))
    ask_start(tmp_path, capsys)
    before = run_files(tmp_path)
    for answers, field in (
        ({"number": SECRET}, "answers"),
        ([{"number": SECRET, "text": "x"}], "answers.0.number"),
        ([{"number": 1}], "answers.0"),
        ([{"number": 1, "suggestion": 1, "text": SECRET}], "answers.0"),
        ([{"number": 3, "text": SECRET}], "answers.0.number"),
        ([ANSWERS[1]] * 2, "answers.1.number"),
        ([{"number": 1, "suggestion": 97}], "answers.0.suggestion"),
        ([{"number": 1, "text": SECRET}], "answers.0.text"),
    ):
        _, err = ask_resume(
            tmp_path, capsys, "accept", code=2, answers=answers
        )
        assert f"Antwort in ask.{field}" in " ".join(err.split())
        assert SECRET not in err
        assert "97" not in err
        assert run_files(tmp_path) == before
    ask_resume(tmp_path, capsys, "accept", answers=ANSWERS)
    assert saved(tmp_path) == {"answers": ANSWERS}


@pytest.mark.parametrize(("name", "questions", "error"), [
    ("missing", QUESTIONS, "Laufdaten.missing: required"),
    (
        "open_points", [{**QUESTIONS[0], "free_text": SECRET}],
        "Laufdaten.open_points.0.free_text: type",
    ),
])
def test_invalid_questions_still_halt(
    external_package, tmp_path, capsys,  # noqa: F811
    name, questions, error,
):
    ask_package(external_package, questions=questions,
             flow=FLOW_TEXT.replace(
                 'halt_questions = { input = "open_points"',
                 f'halt_questions = {{ input = "{name}"',
             ))
    status = ask_start(tmp_path, capsys)
    assert status["status"] == "awaiting_input"
    assert status["questions_error"] == error
    assert "questions" not in status
    _, err = ask_resume(
        tmp_path, capsys, "accept", code=2, answers=ANSWERS
    )
    assert error in " ".join(err.split())
    ask_resume(tmp_path, capsys, "accept", answers=[])
    assert saved(tmp_path) == {"answers": []}


@pytest.mark.parametrize(("change", "field"), [
    ({"text": " "}, "0.text"),
    ({"kind": None}, "0.kind"),
    ({"extra": 1}, "0.extra"),
    ({"suggestions": [{"text": "x"}]}, "0.suggestions.0.refs"),
    ({"refs": [{"origin": "x"}]}, "0.refs.0.value"),
    ({"refs": [{"origin": "x", "value": "y", "line": 1}]}, "0.refs.0"),
    ({"refs": [{"origin": "x", "value": "y", "path": "z", "line": 0}]},
     "0.refs.0.line"),
])
def test_question_form(change, field):
    validate(QUESTIONS, QUESTIONS_SCHEMA, "q", property_paths=True)
    with pytest.raises(BindingError, match=rf"^q\.{field}: "):
        validate([{**QUESTIONS[0], **change}], QUESTIONS_SCHEMA, "q",
                 property_paths=True)


def test_state_without_declaration_leaves_answers_to_the_package():
    plain = replace(STATE, halt_questions=None)
    assert halt_questions(plain, {}) == {}
    check_answers(plain, {}, "eigenes Feld")


@pytest.mark.parametrize("field", ["number", "suggestion"])
def test_integral_float_is_no_reference(field):
    answer = {"number": 1, "suggestion": 2}
    check_answers(STATE, {"points": QUESTIONS}, [answer])
    where = rf"answers\.0\.{field}: type"
    with pytest.raises(BindingError, match=where):
        check_answers(
            STATE, {"points": QUESTIONS},
            [{**answer, field: float(answer[field])}],
        )


def test_decision_state_of_the_review_pattern_keeps_its_contract(
    external_package,  # noqa: F811
):
    own = '''
[vocabulary]
kinds = ["own"]
events = ["asked"]

[[state]]
id = "ask"
kind = "decision"
operation = [{ do = "turn", template = "write" }]
halt_questions = { input = "open_points" }

[[transition]]
source = "ask"
event = "correct"
target = "implement"

[[transition]]
source = "ask"
event = "source"
target = "implement"

[[transition]]
source = "ask"
event = "accept"
target = "finished"
'''
    path = ask_package(external_package, flow=FLOW.replace(
        'ops = "ki_dev.runner.cli"', 'ops = "./ask"'
    ) + own)
    (external_package / "ask.py").write_text("", "utf-8")
    ops = load_package_ops(load_flow_file(path))
    call = Call(BeadInput(id="x-1", title="T", description="D"))
    handoff = Handoff("ask", {}, "a", "op")

    def read(**answer):
        return ops.read(call, handoff, json.dumps(answer))

    assert "decision_text" in ops.output_schemas["ask"]["properties"]
    update, event = read(
        event="correct", decision_text="Variante B", answers=ANSWERS
    )
    assert event == "correct"
    assert update == {
        "decision_text": "Variante B", "decision_state": "ask",
        "answers": ANSWERS,
    }
    assert read(event="accept")[0]["answers"] == []
    with pytest.raises(AnswerError, match="decision_text: required"):
        read(event="correct", answers=ANSWERS)
    with pytest.raises(AnswerError, match=r"answers\.0\.number: "):
        read(event="accept", answers=[{"number": SECRET, "text": "x"}])


def _digest_without_field(flow):
    """Fingerabdruck, wie er vor dem Feld ``halt_questions`` war."""
    document = asdict(flow)
    del document["edges"], document["root"]
    for state in document["states"].values():
        del state["halt_questions"]
        if state["answer_schema"] is None:
            del state["answer_schema"]
    for binding in document["bindings"].values():
        if not binding["params"]:
            del binding["params"]
    encoded = json.dumps([document, RUN_DOC], sort_keys=True)
    return hashlib.sha256(encoded.encode()).hexdigest()


def test_digest_changes_only_with_the_declaration(
    external_package,  # noqa: F811
):
    shipped = load_flow("implement")
    assert flow_digest(shipped) == _digest_without_field(shipped)
    asking = load_flow_file(ask_package(external_package))
    assert flow_digest(asking) != _digest_without_field(asking)


@pytest.mark.parametrize(("old", "new", "message"), [
    ('operation = [{ do = "save" }]\n',
     'operation = [{ do = "save" }]\n' + HALT,
     r"state\.save\.halt_questions: nur für Turn-Zustände ohne role"),
    ('template = "ask" }]\nhalt',
     'template = "ask", role = "reader" }]\nhalt',
     r"state\.ask\.halt_questions: nur für Turn-Zustände ohne role"),
    (HALT, HALT + 'answer_schema = { required = ["answers"], '
     'properties = { answers = {} } }\n',
     r"state\.ask\.halt_questions: .* verlangt answers bei accept"),
    (HALT, HALT + 'answer_schema = { properties = { answers = {} }, '
     'allOf = [{ '
     'if = { properties = { event = { const = "again" } } }, '
     'then = { required = ["answers"] } }] }\n',
     r"state\.ask\.halt_questions: .* verlangt answers bei again"),
    (HALT, HALT + 'answer_schema = { required = ["note"], '
     'properties = { answers = {}, note = { type = "string" } }, '
     'allOf = [{ if = { required = ["event", "note"], '
     'properties = { event = { const = "again" } } }, '
     'then = { required = ["answers"] } }] }\n',
     r"state\.ask\.halt_questions: .* verlangt answers bei again"),
    (HALT, HALT + 'answer_schema = { properties = { answers = {} }, '
     'anyOf = [{ required = ["answers"] }] }\n',
     r"state\.ask\.halt_questions: .* verlangt answers bei accept"),
    (HALT, HALT + 'answer_schema = { properties = { answers = {} }, '
     'anyOf = [{ properties = { event = { const = "accept" } } }, '
     '{ required = ["answers"] }] }\n',
     r"state\.ask\.halt_questions: .* verlangt answers bei again"),
    ('input = "open_points", ', "", r"halt_questions: required"),
])
def test_declaration_errors_are_load_errors(
    external_package, old, new, message,  # noqa: F811
):
    roles = '[roles.reader]\nbeads = "none"\nworktree = "read"\n\n'
    text = FLOW_TEXT.replace("[vocabulary]", roles + "[vocabulary]")
    assert old in text
    path = ask_package(external_package, flow=text.replace(old, new, 1))
    with pytest.raises(FlowError, match=message):
        load_package_ops(load_flow_file(path))


def test_alternative_without_answers_is_no_load_error(
    external_package,  # noqa: F811
):
    own = (
        'answer_schema = { properties = { answers = {}, note = {} }, '
        'anyOf = [{ required = ["answers"] }, '
        '{ required = ["note"] }] }\n'
    )
    path = ask_package(external_package, flow=FLOW_TEXT.replace(
        HALT, HALT + own, 1
    ))
    load_package_ops(load_flow_file(path))


OWN_OPS = '''\
from ki_dev.handoff.package import EventOps


class Ops(EventOps):
    @property
    def output_schemas(self):
        schemas = super().output_schemas
        if {answers}:
            schemas["ask"]["properties"]["answers"] = {{}}
        return schemas


def package_ops(flow):
    return Ops(flow)
'''


@pytest.mark.parametrize("answers", [False, True])
def test_own_package_ops_must_accept_answers(
    external_package, answers,  # noqa: F811
):
    path = ask_package(external_package)
    module = external_package / "ask.py"
    module.write_text(OWN_OPS.format(answers=answers), "utf-8")
    if answers:
        load_package_ops(load_flow_file(path))
        return
    with pytest.raises(FlowError, match=(
        r"state\.ask\.halt_questions: Antwortschema ohne answers"
    )):
        load_package_ops(load_flow_file(path))


def test_statechart_state_carries_the_declaration(
    external_package,  # noqa: F811
):
    ask_package(external_package)
    turn = {"do": "turn", "template": "ask"}
    states = {
        "ask": {"initial": True, "transitions": [
            {"event": "accept", "target": "finished"},
        ]},
        "finished": {"final": True},
    }
    flow = parse_flow({
        "name": "ask", "vocabulary": {"kinds": ["work", "final"]},
        "state": {
            "ask": {"kind": "work", "operation": [turn],
                    "halt_questions": {"input": "points"}},
            "finished": {"kind": "final"},
        },
        "statechart": {"states": states},
    }, external_package)
    assert flow.state("ask").halt_questions == {"input": "points"}
