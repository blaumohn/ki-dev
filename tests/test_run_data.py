"""Laufdaten nach Antworten: Turn ersetzt, Bindung behält null."""

import json
from dataclasses import replace

import pytest

from ki_dev.flow.run_data import apply_turn_update, with_turn_update
from ki_dev.handoff import projection
from ki_dev.handoff.projection import Package
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.run_store import RunStore
from ki_dev.runner.bound import BoundOperations
from ki_dev.runner.package import PackageRunner
from tests.guideline_fixtures import PHASES, write_guidelines
from tests.package_fixtures import catalog, text_flow
from tests.test_handoff_golden import PREFLIGHT, _verdict
from tests.turn_helpers import project_turn


def test_turn_update_with_none_removes_key_and_sets_the_rest():
    data = {"feedback": "ALT", "keep": 1}
    apply_turn_update(data, {"feedback": None, "new": 2})
    assert data == {"keep": 1, "new": 2}
    apply_turn_update(data, {"feedback": None})
    assert data == {"keep": 1, "new": 2}


def test_binding_update_keeps_none_as_value():
    data = {"run_base": {"a": 1}}
    apply_turn_update(data, {"run_base": None}, keep_none=True)
    assert data == {"run_base": None}


def test_with_turn_update_leaves_the_original_untouched():
    data = {"feedback": "ALT"}
    assert with_turn_update(data, {"feedback": None}) == {}
    assert data == {"feedback": "ALT"}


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


def test_projection_drops_feedback_of_an_earlier_turn_without_it(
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
    assert "feedback" not in data
