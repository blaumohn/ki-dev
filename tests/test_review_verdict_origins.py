"""Zweiter Review-Zustand: Herkunft von ``verdict`` als Liste, geprüft
beim Laden; das Urteil des antwortenden Reviews erreicht Korrektur und
Entscheidung."""

from __future__ import annotations

import re

import pytest

from ki_dev.flow.model import FlowError, load_flow, parse_flow
from ki_dev.flow_ops.review import package_ops
from ki_dev.handoff.package import load_package_ops
from ki_dev.handoff.rendering import (
    InputMissingError,
    Rendering,
    missing_input,
)
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.context.checks import CheckList
from ki_dev.run_store import RunStore
from ki_dev.runner.bound import BoundOperations
from ki_dev.runner.package import PackageRunner
from ki_dev.runner.protocol import AwaitingAnswer
from tests.review_second_fixtures import second_flow, second_raw
from tests.source_helpers import TRANSCRIPTS, verbatim_sources

BOTH = ("map.review", "map.second")
ISSUE = BeadInput(
    id="x-1", title="T", description="D", design="E",
    acceptance_criteria="1. [error] Fehler gemeldet",
    source_refs=["a.md#L1-L2"],
)


def test_two_review_states_load_with_both_origins():
    flow = second_flow()
    for state in ("map.correction", "map.decision"):
        (operation,) = flow.state(state).operations
        assert operation.inputs == (("verdict", BOTH),)
    assert flow.state("map.second").kind == "review"
    (passed,) = flow.candidates("map.review", "PASS")
    assert passed.target == "map.second"
    package_ops(flow)


def test_single_origin_stays_a_name():
    (known,) = load_flow("map").state("map.correction").operations
    assert known.inputs == (("verdict", "map.review"),)


def test_origin_list_works_under_from_form():
    raw = second_raw(origins={"from": ["review", "second"],
                              "optional": True})
    flow = parse_flow(raw)
    (operation,) = flow.state("map.correction").operations
    assert operation.inputs == (
        ("verdict", {"from": BOTH, "optional": True}),
    )


def _load_package(raw):
    flow = parse_flow(raw)
    load_package_ops(flow)


@pytest.mark.parametrize(
    ("kwargs", "path"),
    [
        ({"origins": "review"}, "state.map.correction.input.verdict"),
        (
            {"origins": ("review", "second"), "decision": "review"},
            "state.map.decision.input.verdict",
        ),
    ],
)
def test_review_state_missing_from_origins_is_named(kwargs, path):
    with pytest.raises(FlowError) as raised:
        _load_package(second_raw(**kwargs))
    assert str(raised.value) == (
        f"map.toml: {path}: map.second fehlt als Herkunft"
    )


def test_origin_without_review_kind_is_rejected():
    raw = second_raw(origins=("review", "second", "write"))
    with pytest.raises(FlowError) as raised:
        _load_package(raw)
    assert str(raised.value) == (
        "map.toml: state.map.correction.input.verdict: "
        "map ist kein Zustand der Art review"
    )


def test_unknown_name_in_list_is_rejected():
    raw = second_raw(origins=("review", "nirgends"))
    with pytest.raises(
        FlowError,
        match=re.escape("input.correction.verdict: unbekannt nirgends"),
    ):
        parse_flow(raw)


def test_unknown_name_in_from_form_list_is_rejected():
    raw = second_raw(origins={"from": ["review", "nirgends"],
                              "optional": False})
    with pytest.raises(FlowError, match="unbekannt nirgends"):
        parse_flow(raw)


@pytest.mark.parametrize("origins", [[], ["review", "review"]])
def test_empty_or_repeated_origin_list_is_rejected(origins):
    with pytest.raises(FlowError, match="input"):
        parse_flow(second_raw(origins=origins))


def test_missing_verdict_names_all_origins():
    flow = second_flow()
    (operation,) = flow.state("map.correction").operations
    with pytest.raises(InputMissingError) as raised:
        missing_input("Übergabe in map.correction",
                      operation.inputs, {})
    assert str(raised.value) == (
        "Übergabe in map.correction braucht verdict "
        "(aus map.review oder map.second)"
    )


def test_missing_verdict_keeps_wording_for_single_origin():
    with pytest.raises(InputMissingError) as raised:
        missing_input("Übergabe in x", (("verdict", "map.review"),), {})
    assert str(raised.value) == (
        "Übergabe in x braucht verdict (aus map.review)"
    )


def _verdict(event, detail=None, ref=None):
    return {"event": event, "detail": detail, "requirement_ref": ref}


def _run(tmp_path, answers):
    flow = second_flow()
    ops = package_ops(flow)
    rendering = Rendering(
        lambda: ISSUE, flow, load_package_ops(flow),
        lambda _turn, _issue: (), checks=CheckList("Profil", ()),
        resolve_sources=verbatim_sources,
    )
    handed = {}

    def turns(handoff):
        if handoff.state == "map.correction":
            handed["text"] = rendering.text(
                handoff.state, handoff.data, handoff.path,
                guards=handoff.guards, relay=True,
                subagents_locked=False, transcripts=TRANSCRIPTS,
            )
            raise AwaitingAnswer
        if handoff.state in answers:
            event, update = answers[handoff.state]
            return {"event": event, "update": {"verdict": update}}
        return {"event": "done", "update": {}}

    runner = PackageRunner(
        flow, BoundOperations({}, {}), RunStore(tmp_path, "second"),
        model=ops.model, turns=turns,
        flow_limits=ops.flow_limits,
        flow_limits_schema=ops.flow_limits_schema,
    )
    return runner.start({}), handed


def test_fix_of_second_review_reaches_correction(tmp_path):
    result, handed = _run(tmp_path, {
        "map.review": ("PASS", _verdict("PASS", "Befund des ersten")),
        "map.second": (
            "fix", _verdict("fix", "Befund des zweiten Reviews", "AC3"),
        ),
    })
    assert result["state"] == "map.correction"
    assert result["path"][-1].source == "map.second"
    assert result["data"]["verdict"]["requirement_ref"] == "AC3"
    assert "Befund des zweiten Reviews" in handed["text"]
    assert "AC3" in handed["text"]
    assert "Befund des ersten" not in handed["text"]
