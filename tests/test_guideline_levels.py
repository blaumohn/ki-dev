"""Leitlinienauswahl nach Bead und Eltern-Beads (ki-dev-ablauf-2bgu.11).

Echte Klassen: ``load_guidelines``, ``guideline_choice``, ``Rendering``;
nur der Beads-Zugriff der CLI-Tests ist ersetzt."""

from __future__ import annotations

from dataclasses import replace

import pytest

from ki_dev.flow.model import load_flow
from ki_dev.handoff.boundary import guideline_choice
from ki_dev.handoff.package import load_package_ops
from ki_dev.handoff.rendering import Rendering
from ki_dev.ops.context.bead_input import (
    BeadInput,
    BeadInputInvalidError,
    GuidelineLevel,
)
from ki_dev.ops.context.blocks import state_turn
from ki_dev.ops.context.checks import CheckList
from ki_dev.ops.context.guideline_levels import (
    apply_levels,
    level_problems,
)
from ki_dev.ops.context.guidelines import select_guidelines
from ki_dev.ops.context.guidelines_source import load_guidelines
from ki_dev.runner.turns import declared_turns
from tests.guideline_fixtures import REPO, SOURCES, write_guidelines
from tests.source_helpers import TRANSCRIPTS, verbatim_sources
from tests.test_runner_cli_package import (
    project,
)

__all__ = ["project"]

SOURCE = str(SOURCES[0].path)
OTHER = str(SOURCES[1].path)
# Auswahl der Rolle implement.write in den Fixture-Quellen.
ROLE = ["common", "shared", "implement-task"]
ISSUE = {
    "id": "x-1", "title": "Auftrag", "description": "Text",
    "design": "Design", "acceptance_criteria": "1. [error] Ergebnis",
    "source_refs": ["a.md#L1-L2"],
}


def _level(bead_id, add=(), remove=(), source=SOURCE):
    return GuidelineLevel(
        bead_id, {source: (tuple(add), tuple(remove))}
    )


def _issue(*levels):
    return BeadInput(**ISSUE, guideline_levels=tuple(levels))


@pytest.fixture
def documents(tmp_path):
    write_guidelines(tmp_path)
    return load_guidelines(tmp_path)


def _ids(sections, source=SOURCE):
    return [s.id for s in sections if s.source == source]


def _apply(documents, *levels):
    selected = select_guidelines(documents, "implement.write")
    return apply_levels(documents, selected, levels)


def test_add_inserts_in_source_order(documents):
    chosen = _apply(documents, _level("x-1", add=["map-task"]))
    assert _ids(chosen) == [
        "common", "shared", "map-task", "implement-task",
    ]
    assert _ids(chosen, OTHER) == ROLE


def test_remove_drops_entry_of_the_role(documents):
    chosen = _apply(documents, _level("x-1", remove=["implement-task"]))
    assert _ids(chosen) == ["common", "shared"]


def test_remove_of_unchosen_known_id_changes_nothing(documents):
    selected = select_guidelines(documents, "implement.write")
    chosen = apply_levels(
        documents, selected, [_level("x-1", remove=["map-review"])]
    )
    assert chosen == selected


def test_without_levels_selection_is_returned_unchanged(documents):
    selected = select_guidelines(documents, "implement.write")
    assert apply_levels(documents, selected, ()) is selected


def test_parent_level_acts_on_child(documents):
    chosen = _apply(
        documents,
        _level("x-0", add=["map-task"]),
        _level("x-1"),
    )
    assert "map-task" in _ids(chosen)


def test_child_remove_cancels_parent_add(documents):
    chosen = _apply(
        documents,
        _level("x-0", add=["map-task"]),
        _level("x-1", remove=["map-task"]),
    )
    assert "map-task" not in _ids(chosen)


def test_child_add_cancels_parent_remove(documents):
    chosen = _apply(
        documents,
        _level("x-0", remove=["implement-task"]),
        _level("x-1", add=["implement-task"]),
    )
    assert _ids(chosen) == ROLE[:2] + ["implement-task"]


def test_problems_name_bead_and_field_path_without_rule_text(documents):
    levels = (
        _level("x-0", add=["gibt-es-nicht"], source="fremd.yaml"),
        GuidelineLevel("x-1", {SOURCE: (
            ("common", "nein"), ("shared", "common"),
        )}),
    )
    assert level_problems(documents, levels) == (
        "Bead x-0: metadata.handoff.guidelines[fremd.yaml]:"
        " unbekannte Leitlinienquelle",
        f"Bead x-1: metadata.handoff.guidelines[{SOURCE}]"
        ".add[1]: unbekannte Abschnitts-ID",
        f"Bead x-1: metadata.handoff.guidelines[{SOURCE}]"
        ".remove[1]: auch in add",
    )
    assert level_problems(documents, ()) == ()


def test_unknown_remove_id_is_reported(documents):
    (problem,) = level_problems(
        documents, [_level("x-1", remove=["nein"])]
    )
    assert problem.endswith(".remove[0]: unbekannte Abschnitts-ID")


# --- Auswahl über guideline_choice und Rendering ---------------------


def _render(issue, state="implement", flow=None, data=None):
    flow = flow or load_flow("implement")
    rendering = Rendering(
        lambda: issue, flow, load_package_ops(flow),
        guideline_choice(flow, issue),
        checks=CheckList("Profil", ()),
        resolve_sources=verbatim_sources,
    )
    text = rendering.text(
        state, data or {}, [], guards=frozenset(), relay=True,
        subagents_locked=False, transcripts=TRANSCRIPTS,
    )
    return rendering, text


def test_block_of_every_guided_turn_gets_the_bead_choice(
    tmp_path, monkeypatch
):
    write_guidelines(tmp_path)
    monkeypatch.chdir(tmp_path)
    issue = _issue(_level("x-1", add=["map-task"]))
    rendering, text = _render(issue)
    assert _ids(rendering.subject.guidelines) == [
        "common", "shared", "map-task", "implement-task",
    ]
    assert text.index("Q0:map-task") < text.index("Q0:implement-task")
    flow = load_flow("implement")
    review = state_turn(flow, "implement.review")
    assert "guidelines" in review.context
    chosen = guideline_choice(flow, issue)(review, issue)
    assert "map-task" in _ids(chosen)


def test_remove_in_bead_leaves_block(tmp_path, monkeypatch):
    write_guidelines(tmp_path)
    monkeypatch.chdir(tmp_path)
    _, text = _render(_issue(_level("x-1", remove=["implement-task"])))
    assert "Q0:implement-task" not in text
    assert "Q0:shared" in text


def test_turn_without_guidelines_gets_none_despite_choice(
    tmp_path, monkeypatch
):
    write_guidelines(tmp_path)
    monkeypatch.chdir(tmp_path)
    flow = load_flow("implement")
    assert "guidelines" not in state_turn(
        flow, "implement.correction"
    ).context
    verdict = {
        "event": "fix", "detail": "D", "requirement_ref": None,
    }
    rendering, text = _render(
        _issue(_level("x-1", add=["map-task"])),
        "implement.correction", flow, {"verdict": verdict},
    )
    assert rendering.subject.guidelines == ()
    assert "map-task" not in text


def test_real_sources_add_ressourcen_in_materialize_write(monkeypatch):
    monkeypatch.chdir(REPO)
    flow = load_flow("materialize")
    path = ".ki-dev/leitlinien/programmierleitlinie.de.yaml"
    role = select_guidelines(load_guidelines(REPO), "materialize.write")
    marker = f"--- {path}#ressourcen ---"
    assert "ressourcen" not in [s.id for s in role if s.source == path]
    issue = _issue(_level("x-1", add=["ressourcen"], source=path))
    rendering, text = _render(issue, "materialize", flow)
    assert marker in text


def test_start_check_names_bead_and_field_path(tmp_path, monkeypatch):
    write_guidelines(tmp_path)
    monkeypatch.chdir(tmp_path)
    flow = load_flow("implement")
    issue = _issue(_level("x-9", add=["nein"]))
    with pytest.raises(BeadInputInvalidError) as caught:
        guideline_choice(flow, issue)
    assert caught.value.problems == (
        f"Bead x-9: metadata.handoff.guidelines[{SOURCE}]"
        ".add[0]: unbekannte Abschnitts-ID",
    )


def test_choice_checks_the_issue_it_is_called_with(
    tmp_path, monkeypatch
):
    write_guidelines(tmp_path)
    monkeypatch.chdir(tmp_path)
    flow = load_flow("implement")
    broken = _issue(_level("x-1", add=["nein"]))
    rendering = Rendering(
        lambda: broken, flow, load_package_ops(flow),
        guideline_choice(flow, _issue()),
        checks=CheckList("Profil", ()),
        resolve_sources=verbatim_sources,
    )
    with pytest.raises(BeadInputInvalidError):
        rendering.text(
            "implement", {}, [], guards=frozenset(), relay=True,
            subagents_locked=False, transcripts=TRANSCRIPTS,
        )


def _without_guidelines(flow):
    def strip(context):
        return tuple(item for item in context if item != "guidelines")

    states = {
        name: replace(state, operations=tuple(
            replace(op, context=strip(op.context))
            for op in state.operations
        ))
        for name, state in flow.states.items()
    }
    transitions = tuple(
        replace(edge, turn=replace(
            edge.turn, context=strip(edge.turn.context)
        ) if edge.turn else None)
        for edge in flow.transitions
    )
    return replace(flow, states=states, transitions=transitions)


def test_flow_without_guided_turn_ignores_invalid_choice(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)  # keine Quellen: nichts wird gelesen
    flow = _without_guidelines(load_flow("implement"))
    issue = _issue(_level("x-1", add=["nein"], source="fremd.yaml"))
    choose = guideline_choice(flow, issue)
    for turn in declared_turns(flow):
        assert choose(turn, issue) == ()


def test_same_flow_with_a_guided_turn_rejects_the_choice(
    tmp_path, monkeypatch
):
    write_guidelines(tmp_path)
    monkeypatch.chdir(tmp_path)
    issue = _issue(_level("x-1", add=["nein"], source="fremd.yaml"))
    guideline_choice(_without_guidelines(load_flow("implement")), issue)
    with pytest.raises(BeadInputInvalidError):
        guideline_choice(load_flow("implement"), issue)
