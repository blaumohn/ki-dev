"""Leitlinienauswahl im Bead lesen: Ebenen und Formfehler
(ki-dev-ablauf-2bgu.11). bd ist ersetzt wie in test_beads_reader."""


import pytest

from ki_dev.ops.context.beads_reader import BeadsReadError, read_issue
from tests.test_beads_reader import _install_graph, _node


def _chosen(node, choice):
    node.setdefault("metadata", {}).setdefault("handoff", {})[
        "guidelines"
    ] = choice
    return node


def test_guideline_levels_run_from_root_to_bead_through_non_epics(
    monkeypatch, tmp_path
):
    graph = {
        "x-1": _chosen(_node("x-1", "middle"), {"q.yaml": {
            "remove": ["c"]}}),
        "middle": _chosen(_node("middle", "outer", context="M"), {
            "q.yaml": {"add": ["b"]}}),
        "outer": _node("outer", kind="epic", context="O"),
    }
    _chosen(graph["outer"], {"q.yaml": {"add": ["a"], "remove": ["z"]}})
    _install_graph(monkeypatch, tmp_path, graph)
    issue = read_issue("x-1", tmp_path)
    assert [(level.bead_id, dict(level.choice)) for level in
            issue.guideline_levels] == [
        ("outer", {"q.yaml": (("a",), ("z",))}),
        ("middle", {"q.yaml": (("b",), ())}),
        ("x-1", {"q.yaml": ((), ("c",))}),
    ]
    assert issue.parent_ids == ("middle", "outer")


def test_beads_without_a_choice_add_no_level(monkeypatch, tmp_path):
    _install_graph(monkeypatch, tmp_path, {
        "x-1": _node("x-1", "outer"),
        "outer": _node("outer", context="O"),
    })
    assert read_issue("x-1", tmp_path).guideline_levels == ()


@pytest.mark.parametrize(
    ("choice", "path"),
    [
        ({}, "metadata.handoff.guidelines"),
        ([], "metadata.handoff.guidelines"),
        ({"q.yaml": {}}, "metadata.handoff.guidelines[q.yaml]"),
        ({"q.yaml": []}, "metadata.handoff.guidelines[q.yaml]"),
        ({"q.yaml": {"add": "GEHEIM"}},
         "metadata.handoff.guidelines[q.yaml].add"),
        ({"q.yaml": {"add": []}},
         "metadata.handoff.guidelines[q.yaml].add"),
        ({"q.yaml": {"add": ["Groß-GEHEIM"]}},
         "metadata.handoff.guidelines[q.yaml].add[0]"),
        ({"q.yaml": {"remove": ["-geheim"]}},
         "metadata.handoff.guidelines[q.yaml].remove[0]"),
        ({"q.yaml": {"add": ["a", "a"]}},
         "metadata.handoff.guidelines[q.yaml].add"),
        ({"q.yaml": {"add": ["a"], "geheim": ["a"]}},
         "metadata.handoff.guidelines[q.yaml]"),
        ({"q.yaml": None}, "metadata.handoff.guidelines[q.yaml]"),
    ],
)
@pytest.mark.parametrize("where", ["bead", "parent", "epic"])
def test_invalid_guideline_choice_names_the_field_path_only(
    monkeypatch, tmp_path, choice, path, where
):
    kind = "epic" if where == "epic" else "task"
    graph = {
        "x-1": _node("x-1", None if where == "bead" else "up"),
        "up": _node("up", kind=kind),
    }
    broken = "x-1" if where == "bead" else "up"
    _chosen(graph[broken], choice)
    _install_graph(monkeypatch, tmp_path, graph)
    with pytest.raises(BeadsReadError) as info:
        read_issue("x-1", tmp_path)
    assert str(info.value) == (
        f"Ungültige Metadaten in Bead {broken}: {path}"
    )
    assert "geheim" not in str(info.value).lower()
