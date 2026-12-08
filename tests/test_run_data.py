"""Laufdaten nach Antworten: null bleibt ein Wert."""

import json
from dataclasses import replace

import pytest

from ki_dev.flow.run_data import apply_turn_update, with_turn_update
from ki_dev.flow_ops.review.model import FinalizationModel
from ki_dev.handoff import projection
from ki_dev.handoff.projection import Package
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.run_store import RunStore
from ki_dev.runner.bound import BindingError, BoundOperations
from ki_dev.runner.package import PackageRunner
from tests.guideline_fixtures import PHASES, write_guidelines
from tests.package_fixtures import catalog, text_flow
from tests.test_handoff_golden import PREFLIGHT, _verdict
from tests.turn_helpers import project_turn


def test_turn_update_keeps_none_as_value_and_sets_the_rest():
    data = {"feedback": "ALT", "keep": 1}
    apply_turn_update(data, {"feedback": None, "new": 2})
    assert data == {"feedback": None, "keep": 1, "new": 2}


def test_with_turn_update_keeps_none_and_spares_the_original():
    data = {"feedback": "ALT"}
    merged = with_turn_update(data, {"feedback": None})
    assert merged == {"feedback": None}
    assert data == {"feedback": "ALT"}


def _bound(schema):
    specs = catalog()
    specs["text.review"] = replace(
        specs["text.review"],
        execute=lambda _value: {"event": "PASS"},
        input_schema=schema,
    )
    flow = text_flow()
    return BoundOperations(flow.bindings, specs)


def test_bound_operation_receives_none_where_schema_allows_it():
    bound = _bound({
        "type": "array", "prefixItems": [{"type": ["string", "null"]}],
        "minItems": 1, "maxItems": 1,
    })
    data = {"source": "x"}
    apply_turn_update(data, {"text": None})
    assert bound.inputs("check_text", data) == [None]


def test_bound_operation_reports_a_really_missing_input():
    bound = _bound({"type": "array"})
    with pytest.raises(
        BindingError, match=r"op\.check_text\.input\.text: fehlt"
    ):
        bound.inputs("check_text", {"source": "x"})


def test_bound_operation_rejects_none_by_schema_not_as_missing():
    bound = _bound({
        "type": "array", "prefixItems": [{"type": "string"}],
        "minItems": 1, "maxItems": 1,
    })
    with pytest.raises(BindingError) as error:
        bound.inputs("check_text", {"text": None})
    assert "op.check_text.input" in str(error.value)
    assert "fehlt" not in str(error.value)


def test_beads_accepted_only_for_a_present_list():
    model = FinalizationModel.__new__(FinalizationModel)
    model.data = {"changed_beads": None}
    assert not model.beads_accepted()
    assert not model.run_bead_changed()
    model.data = {"changed_beads": ["x-1"], "bead_id": "x-1"}
    assert model.beads_accepted()
    assert model.run_bead_changed()
    model.data = {}
    assert not model.beads_accepted()


def test_runner_keeps_none_result_of_a_binding_in_run_data(tmp_path):
    specs = catalog()
    specs["text.normalize"] = replace(
        specs["text.normalize"],
        execute=lambda _value: None,
        output_schema={"type": ["string", "null"]},
    )
    specs["text.review"] = replace(
        specs["text.review"],
        execute=lambda _value: {"event": "PASS"},
        input_schema={"type": "array", "minItems": 1},
    )
    flow = text_flow()
    run = PackageRunner(
        flow,
        BoundOperations(flow.bindings, specs),
        RunStore(tmp_path, "null-result"),
    )
    result = run.start({"source": "Text"})
    assert result["state"] == "accepted"
    assert "text" in result["data"]
    assert result["data"]["text"] is None


@pytest.fixture
def implement_project(tmp_path, monkeypatch):
    write_guidelines(tmp_path, (*PHASES, "investigate"))
    monkeypatch.chdir(tmp_path)
    issue = BeadInput(
        id="x-1", title="Titel", description="D", design="E",
        acceptance_criteria="1. Ergebnis\n2. [error] Fehlerfall",
        source_refs=["quelle.md#L1"],
    )
    monkeypatch.setattr(projection, "read_issue", lambda *_: issue)
    seen = []  # erster Aufruf: Prüfung der Antwort vor dem Runner
    original = Package.check_edge

    def spy(self, state, event, data):
        seen.append(dict(data))
        return original(self, state, event, data)

    monkeypatch.setattr(Package, "check_edge", spy)
    return seen


REVIEW = _verdict("fix", "AC1", answers=True)


def test_projection_keeps_none_of_an_earlier_binding_answer(
    implement_project,
):
    project_turn(
        "implement", "implement.review", (
            ("implement.review", REVIEW),
            ("implement.preflight", json.dumps(PREFLIGHT)),
        ),
    )
    data = implement_project[0]
    assert data["run_base"] is None
    assert data["reviewed_refs"] is None


def test_projection_replaces_feedback_of_an_earlier_turn_by_none(
    implement_project,
):
    project_turn(
        "implement", "implement.review", (
            ("implement.review", REVIEW),
            ("implement", json.dumps({"feedback": "ALT"})),
            ("implement.correction", "{}"),
        ),
    )
    data = implement_project[0]
    assert data["feedback"] is None


def test_role_answer_with_null_reaches_next_operation(tmp_path):
    from ki_dev.flow.binding import OperationSpec
    from ki_dev.flow.model import load_flow
    from ki_dev.runner.protocol import AwaitingAnswer
    from tests.finalize_helpers import finalization_catalog

    seen = []

    def checked(run_base):
        seen.append(run_base)
        return {
            "event": "checks_passed", "run_base": run_base,
            "reviewed_refs": {}, "facts": [], "report": None,
            "finding": None,
        }

    def turns(handoff):
        if handoff.state != "implement":
            raise AwaitingAnswer
        return {"event": "done", "update": {"run_base": None}}

    flow = load_flow("implement")
    spec = OperationSpec(checked, {"type": "array"}, {"type": "object"})
    run = PackageRunner(
        flow,
        BoundOperations(flow.bindings, {
            **finalization_catalog(), "checks.preflight": spec,
            "checks.final": spec,
        }),
        RunStore(tmp_path, "null-turn"),
        model=FinalizationModel,
        turns=turns,
    )
    result = run.start({"run_base": "alt"})
    assert result["state"] == "implement.review"
    assert result["data"]["run_base"] is None
    assert seen == [None]
