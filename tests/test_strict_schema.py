"""Ganze Zahlen streng: ``integer`` nimmt nur ``int`` an."""

import json
import re
from copy import deepcopy
from pathlib import Path

import pytest

from ki_dev.flow.binding import BindingError, validate
from ki_dev.flow.model import load_flow_file
from ki_dev.handoff.package import AnswerError, Call, load_package_ops
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.runner.handoff import Handoff
from ki_dev.strict_schema import StrictValidator
from tests.halt_question_package import (
    FLOW_TEXT,
    HALT,
    ask_package,
    ask_resume,
    ask_start,
    ask_status,
    run_files,
    saved,
)
from tests.test_flow_package_external import (  # noqa: F401
    external_package,
)

SRC = Path(__file__).parent.parent / "src" / "ki_dev"
SCHEMA = (
    'answer_schema = { properties = { '
    'confirmed = { type = "array", items = { type = "integer" } }, '
    'share = { type = "number" } } }\n'
)
FLOW = FLOW_TEXT.replace(HALT, HALT + SCHEMA)
SAVES_CONFIRMED = FLOW.replace(
    'input = ["answers"]', 'input = ["confirmed"]'
)
DRAFT = "https://json-schema.org/draft/2020-12/schema"
EMBEDDED_DRAFT = SAVES_CONFIRMED.replace(
    'items = { type', f'items = {{ "$schema" = "{DRAFT}", type'
)
OWN_INTEGER = re.compile(
    r"\bredefine(_many)?\(|\bTypeChecker\b|\btype_checker\s*="
)
not_an_int = pytest.mark.parametrize("value", [1.0, 1e2, True])


@pytest.mark.parametrize("flow", [SAVES_CONFIRMED, EMBEDDED_DRAFT])
@not_an_int
def test_halt_answer_is_rejected_and_run_stays_in_the_halt(
    external_package, tmp_path, capsys, value, flow,  # noqa: F811
):
    ask_package(external_package, flow=flow)
    halted = ask_start(tmp_path, capsys)
    before = run_files(tmp_path)
    _, err = ask_resume(
        tmp_path, capsys, "accept", code=2, confirmed=[value]
    )
    assert "Antwort in ask.confirmed.0: type" in " ".join(err.split())
    assert run_files(tmp_path) == before
    assert ask_status(tmp_path, capsys) == halted
    assert (halted["state"], halted["status"]) == (
        "ask", "awaiting_input",
    )


@pytest.mark.parametrize("flow", [SAVES_CONFIRMED, EMBEDDED_DRAFT])
def test_halt_answer_with_int_continues_the_run(
    external_package, tmp_path, capsys, flow,  # noqa: F811
):
    ask_package(external_package, flow=flow)
    ask_start(tmp_path, capsys)
    ask_resume(tmp_path, capsys, "accept", confirmed=[1])
    assert saved(tmp_path) == {"confirmed": [1]}
    assert ask_status(tmp_path, capsys)["state"] == "confirm"


@pytest.fixture
def read(external_package):  # noqa: F811
    """Agentenantwort im Zustand ``ask`` deuten."""
    ops = load_package_ops(
        load_flow_file(ask_package(external_package, flow=FLOW))
    )
    call = Call(BeadInput(id="x-1", title="T", description="D"))
    handoff = Handoff("ask", {}, "a", "op")

    def answer(**fields):
        raw = json.dumps({"event": "accept", **fields})
        return ops.read(call, handoff, raw)[0]

    return answer


@not_an_int
def test_agent_answer_violates_the_answer_schema(read, value):
    with pytest.raises(AnswerError, match=r"ask\.confirmed\.0: type$"):
        read(confirmed=[value])


def test_agent_answer_takes_int_and_any_number(read):
    assert read(confirmed=[1])["confirmed"] == [1]
    for share in (1, 1.0):
        assert read(share=share)["share"] == share


@not_an_int
def test_run_data_and_operation_values_are_strict(value):
    schema = {"type": "object", "additionalProperties": {
        "type": ["integer", "null"],
    }}
    validate({"n": 1, "m": None}, schema, "op.x.output")
    with pytest.raises(BindingError, match=r"^op\.x\.output\.n: type$"):
        validate({"n": value}, schema, "op.x.output")


@pytest.mark.parametrize(("schema", "nest"), [
    (
        {"items": {"$schema": DRAFT, "type": "integer"}},
        lambda value: [value],
    ),
    (
        {"$schema": DRAFT, "properties": {
            "a": {"type": "integer"}, "c": {"$ref": "#"},
        }},
        lambda value: {"c": {"a": value}},
    ),
], ids=["embedded", "root_by_ref"])
def test_declared_draft_keeps_integers_strict(schema, nest):
    given = deepcopy(schema)
    validator = StrictValidator(schema)
    assert validator.is_valid(nest(1))
    assert not validator.is_valid(nest(1.0))
    assert not validator.is_valid(nest(True))
    assert schema == given


def test_number_takes_int_and_float_but_no_bool():
    validator = StrictValidator({"type": "number"})
    assert validator.is_valid(1)
    assert validator.is_valid(1.0)
    assert not validator.is_valid(True)


def test_only_strict_schema_defines_an_integer_check():
    own = {
        path.relative_to(SRC).as_posix() for path in SRC.rglob("*.py")
        if OWN_INTEGER.search(path.read_text(encoding="utf-8"))
    }
    assert own == {"strict_schema.py"}
