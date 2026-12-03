"""Eltern-Abschnitte: echte Übergabe aus dem Leser und Schreibregel."""

import json

import pytest

from ki_dev.ops.context import parent_sections
from ki_dev.ops.context.beads_reader import (
    BeadsReadError,
    read_issue,
)
from ki_dev.ops.context.contract import PARENT_CONTEXT_MAX_CHARS
from tests.fake_bd_command import BdScript
from tests.turn_helpers import render_relayed


def _node(key, parent=None, kind="task", context=None):
    node = {
        "id": key,
        "title": "T",
        "description": "D",
        "design": "Design",
        "acceptance_criteria": "1. [error] AC",
        "issue_type": kind,
        "metadata": {"handoff": {"source_refs": ["a.md#L1"]}},
    }
    if parent:
        node["dependencies"] = [
            {"id": parent, "dependency_type": "parent-child"}
        ]
    if context is not None:
        node["metadata"]["handoff"]["parent_context"] = context
    return node


def _handoff(monkeypatch, tmp_path, graph, state="implement"):
    BdScript(tmp_path, stdout=json.dumps([]), graph=graph).install(
        monkeypatch
    )
    return render_relayed(read_issue("x-1", tmp_path), state)


def test_three_levels_give_three_sections_from_root_to_nearest(
    monkeypatch, tmp_path
):
    graph = {
        "x-1": _node("x-1", "near", context="Eigener Abschnitt"),
        "near": _node("near", "middle", "feature", "Nahes Ziel"),
        "middle": _node("middle", "root", context="Mittleres Ziel"),
        "root": _node("root", kind="epic", context="Wurzelziel"),
    }
    text = _handoff(monkeypatch, tmp_path, graph)
    expected = [
        "Eltern-Abschnitt (root):\nWurzelziel",
        "Eltern-Abschnitt (middle):\nMittleres Ziel",
        "Eltern-Abschnitt (near):\nNahes Ziel",
    ]
    positions = [text.index(part) for part in expected]
    assert positions == sorted(positions)
    assert text.count("Eltern-Abschnitt (") == 3
    assert "Eigener Abschnitt" not in text


def test_missing_section_does_not_stop_the_handoff(
    monkeypatch, tmp_path
):
    graph = {"x-1": _node("x-1", "p"), "p": _node("p", kind="epic")}
    text = _handoff(monkeypatch, tmp_path, graph)
    assert (
        "Eltern-Abschnitt (p): fehlt. Ziel und Idee dort lesen"
        " (bd show p)."
    ) in text


@pytest.mark.parametrize(
    ("size", "allowed"), [(200, True), (201, False)]
)
def test_limit_of_200_applies_to_each_parent(
    monkeypatch, tmp_path, size, allowed
):
    graph = {
        "x-1": _node("x-1", "a"),
        "a": _node("a", "b", context="a" * 200),
        "b": _node("b", "c", context="b" * 200),
        "c": _node("c", context="c" * size),
    }
    if allowed:
        text = _handoff(monkeypatch, tmp_path, graph)
        assert text.count("Eltern-Abschnitt (") == 3
        return
    with pytest.raises(BeadsReadError, match="c: .*parent_context"):
        _handoff(monkeypatch, tmp_path, graph)


@pytest.mark.parametrize("kind", ["blocks", "discovered-from"])
def test_other_relations_give_no_section(monkeypatch, tmp_path, kind):
    node = _node("x-1")
    node["dependencies"] = [{"id": "other", "dependency_type": kind}]
    text = _handoff(monkeypatch, tmp_path, {"x-1": node})
    assert "Eltern-Abschnitt" not in text


@pytest.mark.parametrize(
    "state",
    [
        "map",
        "graph",
        "materialize",
        "map.review",
        "graph.review",
    ],
)
@pytest.mark.parametrize("limit", [PARENT_CONTEXT_MAX_CHARS, 123])
def test_writing_rule_names_field_and_limit_of_the_contract(
    monkeypatch, tmp_path, state, limit
):
    monkeypatch.setattr(
        parent_sections, "PARENT_CONTEXT_MAX_CHARS", limit
    )
    text = _handoff(monkeypatch, tmp_path, {"x-1": _node("x-1")}, state)
    normalized = " ".join(text.split())
    assert "metadata.handoff.parent_context" in normalized
    assert f"höchstens {limit} Zeichen" in normalized


@pytest.mark.parametrize("state", ["map.review", "graph.review"])
def test_review_rates_missing_section_as_fix(
    monkeypatch, tmp_path, state
):
    text = _handoff(monkeypatch, tmp_path, {"x-1": _node("x-1")}, state)
    assert (
        "Fehlt dieser Abschnitt an einem Vorgang, der im Auftrag "
        "Kinder bekam: Befund der Klasse fix."
    ) in " ".join(text.split())


def test_split_proposal_of_materialize_names_the_section(
    monkeypatch, tmp_path
):
    text = _handoff(
        monkeypatch, tmp_path, {"x-1": _node("x-1")}, "materialize"
    )
    assert (
        "Ein Teilungsvorschlag nennt den Wortlaut des "
        "Eltern-Abschnitts."
    ) in " ".join(text.split())
