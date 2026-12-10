"""Modellstufe je Vorgang (``metadata.handoff.model_tier``): Vokabular
im Ablauf, Pflicht der Review-Übergabe von materialize."""

import copy
import json
from dataclasses import replace

import pytest

from ki_dev.flow.model import FlowError, load_flow, parse_flow, read_raw
from ki_dev.flow.review_flow import ReviewFlow
from ki_dev.handoff.turn import bind_flow
from ki_dev.ops.context.bead_input import BeadInput, validate_bead_input
from ki_dev.ops.context.beads_reader import BeadsReadError, read_issue
from ki_dev.runner import cli
from tests.test_beads_reader import _install_graph, _node
from tests.test_flow_map_start import (
    PASS,
    _issue,
    _review_handoffs,
    _start_materialize,
    _worker_turns,
)
from tests.test_flow_map_start import project as project_fixture
from tests.turn_helpers import render_base_handoff, render_handoff

PATH = "metadata.handoff.model_tier"
REFS_PATH = "metadata.handoff.source_refs"
TIERS = ("klein", "mittel", "groß")
BOTH = ("source_refs", "model_tier")
REVIEW_SENTENCE = (
    "Prüfe model_tier: kleinste Stufe, die den Vorgang trägt."
)
BEAD = BeadInput(
    id="x-1", title="Kurz", description="A", design="D",
    acceptance_criteria="1. [error] F", source_refs=["a.md#L1-L2"],
    model_tier="mittel",
)


@pytest.fixture
def project(tmp_path, monkeypatch):
    return project_fixture.__wrapped__(tmp_path, monkeypatch)


def _problems(issue, require=("model_tier",)):
    return validate_bead_input(issue, require, model_tiers=TIERS)


def test_materialize_declares_tiers_and_requires_them_for_review():
    flow = load_flow("materialize")
    assert flow.model_tiers == TIERS
    (write,) = flow.state("materialize").operations
    (review,) = flow.state("materialize.review").operations
    assert "model_tier" not in write.require
    assert "model_tier" in review.require


@pytest.mark.parametrize("tier", TIERS)
def test_known_tier_is_valid(tier):
    assert _problems(replace(BEAD, model_tier=tier)) == ()


@pytest.mark.parametrize(
    "value", [None, "riesig", ["klein"], [], "", "  ", 1]
)
def test_unfit_tier_names_only_the_field_path(value):
    assert _problems(replace(BEAD, model_tier=value)) == (PATH,)


@pytest.mark.parametrize(
    ("change", "paths"),
    [
        ({}, ()),
        ({"model_tier": None}, (PATH,)),
        ({"source_refs": None}, (REFS_PATH,)),
        ({"source_refs": [""]}, (f"{REFS_PATH}[0]",)),
        ({"source_refs": None, "model_tier": None}, (REFS_PATH, PATH)),
    ],
)
def test_refs_and_tier_are_required_together(change, paths):
    assert _problems(replace(BEAD, **change), BOTH) == paths


def test_vocabulary_is_not_remembered_between_calls():
    calls = ((TIERS, ()), (("xl",), (PATH,)), (TIERS, ()))
    for tiers, expected in calls:
        assert validate_bead_input(
            BEAD, BOTH, model_tiers=tiers
        ) == expected


@pytest.mark.parametrize(
    "tiers", [[], ["klein", "klein"], [""], "klein"]
)
def test_invalid_vocabulary_fails_at_load(tiers):
    raw = copy.deepcopy(read_raw("materialize"))
    raw["model_tiers"] = tiers
    with pytest.raises(FlowError, match="model_tiers"):
        parse_flow(raw)


def test_required_tier_without_vocabulary_fails_at_load():
    raw = copy.deepcopy(read_raw("materialize"))
    del raw["model_tiers"]
    with pytest.raises(FlowError, match="require model_tier ohne"):
        bind_flow(parse_flow(raw))


def test_write_handoff_names_the_tiers_of_the_flow_once():
    issue = replace(BEAD, model_tier=None)
    text = render_handoff(issue, "materialize", relay=False)
    assert text.count("klein, mittel, groß") == 1

    raw = copy.deepcopy(read_raw("materialize"))
    raw["model_tiers"] = ["xs", "xl"]
    other = ReviewFlow(parse_flow(raw))
    changed = render_handoff(
        issue, "materialize", flow=other, relay=False
    )
    assert changed.count("(xs, xl)") == 1
    assert "klein, mittel" not in changed


def test_first_review_handoff_asks_for_the_tier_once():
    text = render_base_handoff(BEAD, "materialize.review", relay=False)
    assert text.count(REVIEW_SENTENCE) == 1


def _written(tmp_path, tier):
    """Ohne Modellstufe vor dem ersten Worker-Zug, dann ``tier``."""

    def read(*_args):
        written = _worker_turns(tmp_path) > 0
        return replace(
            _issue(["notizen.md:1"]),
            model_tier=tier if written else None,
        )
    return read


def _run(tmp_path, project, monkeypatch, tier):
    monkeypatch.setattr(cli, "read_issue", _written(tmp_path, tier))
    return _start_materialize(tmp_path, project, [PASS])


def test_run_with_tier_after_done_reaches_review(
    tmp_path, project, monkeypatch
):
    result = _run(tmp_path, project, monkeypatch, "mittel")
    if result.exception:
        raise result.exception
    assert json.loads(result.stdout)["status"] == "finished"
    (review,) = _review_handoffs(tmp_path)
    assert review.count(REVIEW_SENTENCE) == 1


@pytest.mark.parametrize("tier", [None, "riesig", ["klein"], ""])
def test_run_without_fit_tier_stops_before_review(
    tmp_path, project, monkeypatch, tier
):
    result = _run(tmp_path, project, monkeypatch, tier)
    assert result.exit_code == 2, result.output
    assert PATH in json.loads(result.stdout)["reason"]
    assert "riesig" not in result.output
    assert _worker_turns(tmp_path) == 1
    assert _review_handoffs(tmp_path) == []


def _with_tier(node, tier):
    node.setdefault("metadata", {})["handoff"] = {"model_tier": tier}
    return node


def test_parent_with_tier_is_read(monkeypatch, tmp_path):
    outer = _with_tier(_node("outer"), "groß")
    outer["metadata"]["handoff"]["parent_context"] = "Ziel"
    _install_graph(monkeypatch, tmp_path, {
        "x-1": _with_tier(_node("x-1", "outer"), "klein"),
        "outer": outer,
    })
    issue = read_issue("x-1", tmp_path)
    assert issue.model_tier == "klein"
    assert issue.parent_ids == ("outer",)


@pytest.mark.parametrize("value", [["klein"], "", None])
def test_reader_rejects_unfit_tier_with_field_path(
    monkeypatch, tmp_path, value
):
    _install_graph(monkeypatch, tmp_path, {
        "x-1": _with_tier(_node("x-1"), value),
    })
    with pytest.raises(BeadsReadError, match=PATH):
        read_issue("x-1", tmp_path)
