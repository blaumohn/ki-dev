"""Eltern-Abschnitte: echte Übergabe aus dem Leser und Schreibregel."""

import json

import pytest

from ki_dev.ops.context import beads_reader, parent_sections
from ki_dev.ops.context.beads_reader import BeadsReadError, read_issue
from ki_dev.ops.context.contract import PARENT_CONTEXT_MAX_CHARS
from tests.fake_bd_command import BdScript
from tests.handoff_fixtures import bd  # noqa: F401
from tests.turn_helpers import handoff_of, render_relayed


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


def missing(*ids, limit=PARENT_CONTEXT_MAX_CHARS):
    """Erwartete Meldung über Eltern ohne Abschnitt."""
    return (
        "Eltern-Abschnitt fehlt (metadata.handoff.parent_context): "
        f"{', '.join(ids)}. Abhilfe: dort Ziel und Idee eintragen, "
        f"höchstens {limit} Zeichen."
    )


@pytest.mark.parametrize("kind", ["epic", "task", "feature"])
@pytest.mark.parametrize("status", ["open", "closed"])
def test_missing_sections_stop_the_handoff_from_nearest_to_root(
    monkeypatch, tmp_path, kind, status
):
    graph = {
        "x-1": _node("x-1", "near", context="GEHEIM eigen"),
        "near": _node("near", "middle", kind),
        "middle": _node("middle", "root", context="GEHEIM Mitte"),
        "root": _node("root", kind=kind),
    }
    for key in ("near", "middle", "root"):
        graph[key].update(status=status, title="GEHEIM")
    with pytest.raises(BeadsReadError) as info:
        _handoff(monkeypatch, tmp_path, graph)
    assert str(info.value) == missing("near", "root")
    assert "GEHEIM" not in str(info.value)


@pytest.mark.parametrize("limit", [PARENT_CONTEXT_MAX_CHARS, 123])
def test_remedy_names_the_limit_of_the_contract(
    monkeypatch, tmp_path, limit
):
    monkeypatch.setattr(beads_reader, "PARENT_CONTEXT_MAX_CHARS", limit)
    graph = {"x-1": _node("x-1", "p"), "p": _node("p", kind="epic")}
    with pytest.raises(BeadsReadError) as info:
        _handoff(monkeypatch, tmp_path, graph)
    assert str(info.value) == missing("p", limit=limit)


@pytest.mark.parametrize(
    "metadata",
    [None, {}, {"handoff": {}}, {"handoff": {"epic_context": "ALT"}}],
    ids=["ohne-metadata", "ohne-handoff", "leer", "altes-feld"],
)
def test_parent_without_field_is_missing_with_full_path(
    monkeypatch, tmp_path, metadata
):
    parent = _node("p", kind="epic")
    del parent["metadata"]
    if metadata is not None:
        parent["metadata"] = metadata
    graph = {"x-1": _node("x-1", "p"), "p": parent}
    with pytest.raises(BeadsReadError) as info:
        _handoff(monkeypatch, tmp_path, graph)
    assert str(info.value) == missing("p")


@pytest.mark.parametrize("broken", ["near", "root"])
def test_invalid_section_is_reported_before_missing_ones(
    monkeypatch, tmp_path, broken
):
    graph = {
        "x-1": _node("x-1", "near"),
        "near": _node("near", "root"),
        "root": _node("root", kind="epic"),
    }
    graph[broken]["metadata"]["handoff"]["parent_context"] = " "
    with pytest.raises(BeadsReadError) as info:
        _handoff(monkeypatch, tmp_path, graph)
    assert str(info.value) == (
        f"Ungültige Metadaten in Bead {broken}: "
        "metadata.handoff.parent_context"
    )


def test_own_bead_without_section_and_parent_is_read(
    monkeypatch, tmp_path
):
    text = _handoff(monkeypatch, tmp_path, {"x-1": _node("x-1")})
    assert "Eltern-Abschnitt" not in text
    assert "fehlt." not in text


def test_manual_handoff_stops_with_the_same_message(bd):  # noqa: F811
    bd.state["graph"] = {
        "x-1": _node("x-1", "p"), "p": _node("p", kind="epic"),
    }
    with pytest.raises(BeadsReadError) as info:
        handoff_of("implement")
    assert str(info.value) == missing("p")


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
