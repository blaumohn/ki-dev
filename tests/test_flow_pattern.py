"""Topologie-Muster: Phasen expandieren zu ihren Zuständen und
Kanten; Tippfehler in Parametern sind sichtbar."""

from __future__ import annotations

import copy
import re
import tomllib
from pathlib import Path

import pytest

from ki_dev.flow.model import (
    FlowError,
    load_flow,
    load_flow_file,
    parse_flow,
    read_raw,
    with_pattern_catalog,
)


def test_phases_expand_to_their_states_and_edges():
    flow = load_flow("implement")
    for local in ("", ".review", ".correction", ".decision"):
        assert f"implement{local}" in flow.states
    assert "implement.preflight" in flow.states
    assert "map.preflight" not in load_flow("map").states
    # Zweite PASS-Kante: zurückgestellte Prüfungen → Schlussvorlauf.
    passed, deferred = flow.candidates("implement.review", "PASS")
    assert passed.cond == ("full_checks",)
    assert deferred.cond == ("checks_deferred",)
    assert deferred.target == "implement.final_checks"
    assert passed.target == "implement.freeze"
    # Die Tatsachen des Vorlaufs sind Eingabe der Kante, mit Herkunft.
    assert passed.inputs == (("facts", "implement.preflight"),)
    (correction,) = flow.state("implement.correction").operations
    assert correction.inputs == (("verdict", "implement.review"),)
    (map_pass,) = load_flow("map").candidates("map.review", "PASS")
    assert (map_pass.cond, map_pass.target) == ((), "finished")


def _mutated(change) -> dict:
    raw = copy.deepcopy(with_pattern_catalog(read_raw("map")))
    change(raw)
    return raw


def test_phase_actors_default_and_override():
    raw = _mutated(lambda r: r["phase"][0].pop("actor"))
    flow = parse_flow(raw)
    assert [flow.state(name).actor for name in (
        "map", "map.review", "map.correction",
    )] == ["Umsetzer", "Review-Agent", "Umsetzer (bisherige Sitzung)"]

    raw["phase"][0]["actor"] = {
        "write": "Autor", "review": "Prüfer", "correction": "Korrektor",
    }
    flow = parse_flow(raw)
    assert [flow.state(name).actor for name in (
        "map", "map.review", "map.correction",
    )] == ["Autor", "Prüfer", "Korrektor"]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (
            lambda r: r["phase"][0]["actor"].update(revue="x"),
            "phase.0 (map): actor.revue: unbekannt",
        ),
        (
            lambda r: r["phase"][0]["hint"]["review"].update(done="x"),
            "phase.0 (map): hint.review.done: keine Kante",
        ),
        (
            lambda r: r["phase"][0].update(use="gibt_es_nicht"),
            "phase.0 (map): unbekanntes Muster gibt_es_nicht",
        ),
        (
            lambda r: r["phase"][0].pop("next"),
            "phase.0 (map): @next ohne next",
        ),
        (
            lambda r: r["pattern"]["review_core"].update(
                extends="write_review"
            ),
            "extends-Zyklus",
        ),
        (
            lambda r: r["pattern"]["write_review"]["transition"][
                0
            ].update(target="nirgends"),
            "unbekanntes Ziel nirgends",
        ),
    ],
)
def test_parameter_typos_are_visible(change, message):
    with pytest.raises(FlowError, match=re.escape(message)):
        parse_flow(_mutated(change))


REPO = Path(__file__).resolve().parents[1]
REAL_FLOWS = [
    *(
        (path.stem, load_flow)
        for path in sorted((REPO / "src/ki_dev/flow").glob("*.toml"))
    ),
    *(
        (str(path.relative_to(REPO)), load_flow_file)
        for path in sorted((REPO / "workflows").glob("*/*.toml"))
    ),
]


def _correction_templates(flow) -> dict[str, tuple[str, str]]:
    """Je Korrekturzustand: Vorlage der Operation und der Kante
    decision --correct--> correction."""
    result = {}
    for state in flow.states.values():
        if state.kind != "correction":
            continue
        (operation,) = state.operations
        decision = state.id.removesuffix(".correction") + ".decision"
        (edge,) = flow.candidates(decision, "correct")
        result[state.id] = (operation.template, edge.turn.template)
    return result


@pytest.mark.parametrize(
    ("name", "loader"), REAL_FLOWS, ids=[n for n, _ in REAL_FLOWS]
)
def test_correction_state_and_decision_edge_share_the_template(
    name, loader
):
    flow = loader(name if loader is load_flow else REPO / name)
    expected = (
        "correction-investigate" if name == "investigate"
        else "decision-changes"
    )
    for state, templates in _correction_templates(flow).items():
        assert templates == (expected, expected), state


def test_phase_without_correction_template_fails_to_load():
    raw = _mutated(
        lambda r: r["phase"][0]["template"].pop("correction")
    )
    with pytest.raises(FlowError, match="template.correction fehlt"):
        parse_flow(raw)


def test_phase_needs_patterns():
    raw = _mutated(lambda r: r.pop("pattern"))
    with pytest.raises(
        FlowError, match="map.toml: pattern: dependentRequired"
    ):
        parse_flow(raw)


def test_flow_loads_review_patterns_from_shared_catalog():
    raw = read_raw("map")
    assert "pattern" not in raw
    assert raw["pattern_catalog"] == ["ki_dev:review"]
    assert {"review_core", "write_review"} <= set(
        with_pattern_catalog(raw)["pattern"]
    )


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (
            lambda r: r.update(pattern_catalog=["ki_dev:fehlt"]),
            "pattern_catalog: ki_dev:fehlt fehlt",
        ),
        (
            lambda r: r.update(pattern_catalog=["review"]),
            "pattern_catalog: review ohne Quelle",
        ),
        (
            lambda r: r.update(
                pattern={"write_review": {"extends": "review_core"}}
            ),
            "überschreibt gemeinsames Muster",
        ),
    ],
)
def test_shared_catalog_errors_are_visible(change, message):
    raw = copy.deepcopy(read_raw("map"))
    change(raw)
    with pytest.raises(FlowError, match=re.escape(message)):
        parse_flow(raw)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (
            lambda r: r["phase"][0].update(
                input={"review": {"report": "nirgends"}}
            ),
            "input.review.report: unbekannt nirgends",
        ),
        (
            lambda r: r["phase"][0].update(
                input={"review": {"report": "@next"}}
            ),
            "input",
        ),
    ],
)
def test_input_origin_must_be_a_local_or_global_state(change, message):
    raw = _mutated(change)
    with pytest.raises(FlowError, match=message):
        parse_flow(raw)


def test_catalogs_extend_across_sources():
    raw = read_raw("implement")
    assert raw["pattern_catalog"] == [
        "ki_dev:review", "ki_dev:review_preflight", "ki_dev:finalize",
    ]
    flow = parse_flow(raw)
    edge, _final = flow.candidates("implement.review", "PASS")
    assert edge.target == "implement.freeze"
    assert edge.cond == ("full_checks",)
    assert edge.actions == ("note_verdict",)
    assert edge.inputs == (("facts", "implement.preflight"),)
    assert flow.final == ("finished", "error")
    assert flow.state("implement.preflight").kind == "machine"
    assert flow.state("implement.freeze").kind == "finalization"


@pytest.mark.parametrize(
    ("library", "message"),
    [
        ('[pattern.write_review]\nextends = "review_core"\n',
         "write_review doppelt"),
        ('ops = "other.ops"\n[pattern.extra]\n',
         "ops: widersprüchlich"),
        ('[required]\nreview = "PASS"\n[pattern.extra]\n',
         "required.review: widersprüchlich"),
    ],
)
def test_catalog_collisions_are_checked(tmp_path, library, message):
    (tmp_path / "extra.toml").write_text(library)
    raw = read_raw("map")
    raw["pattern_catalog"].append("./extra")
    with pytest.raises(FlowError, match=message):
        with_pattern_catalog(raw, tmp_path)


def test_inheritance_does_not_hide_duplicate_local_edges():
    raw = _mutated(lambda _: None)
    edges = raw["pattern"]["write_review"]["transition"]
    edges.append(copy.deepcopy(edges[-1]))
    with pytest.raises(FlowError, match="doppelter Übergang"):
        parse_flow(raw)


@pytest.mark.parametrize(
    ("local", "repeatable"),
    [
        ("preflight", True),
        ("final_checks", True),
        ("rebase_checks", True),
        ("finalize_history", False),
        ("integrate", False),
    ],
)
def test_only_check_operations_are_repeatable(local, repeatable):
    flow = parse_flow(read_raw("implement"))
    (operation,) = flow.state(f"implement.{local}").operations
    assert operation.repeatable is repeatable


def _reihe(**own):
    path = Path(__file__).parents[1] / "workflows/reihe/reihe.toml"
    return tomllib.loads(path.read_text("utf-8")) | own


def test_flow_adds_own_roles_and_final_to_catalog():
    role = {"beads": "none", "worktree": "read"}
    raw = with_pattern_catalog(
        _reihe(roles={"leser": role}, final=["abbruch"])
    )
    assert list(raw["roles"]) == ["worker", "review", "leser"]
    assert raw["roles"]["leser"] == role
    assert raw["final"] == ["finished", "abbruch"]


@pytest.mark.parametrize(
    ("own", "message"),
    [
        (
            {"roles": {"worker": {"beads": "read"}}},
            "roles: worker steht schon in pattern_catalog "
            "ki_dev:reihe",
        ),
        (
            {"final": ["finished"]},
            "final: finished steht schon in pattern_catalog "
            "ki_dev:reihe",
        ),
        (
            {"final": {"abbruch": {}}},
            "final: andere Form als in pattern_catalog ki_dev:reihe",
        ),
    ],
)
def test_flow_repeating_catalog_role_or_final_fails(own, message):
    with pytest.raises(FlowError, match=re.escape(message)):
        with_pattern_catalog(_reihe(**own))


def test_flow_overriding_other_catalog_part_fails():
    raw = copy.deepcopy(read_raw("map"))
    raw["finding_class"] = {}
    with pytest.raises(
        FlowError,
        match=re.escape(
            "finding_class: überschreibt gemeinsamen Teil aus "
            "pattern_catalog ki_dev:review"
        ),
    ):
        with_pattern_catalog(raw)
