"""Rollenvertrag, feste Auswahl und Ablaufbindung der Leitlinien."""

import json
from dataclasses import replace
from pathlib import Path

import pytest
from typer import Exit

from ki_dev.flow.model import load_flow, parse_flow, read_raw
from ki_dev.flow.templates import lines as lines_of
from ki_dev.handoff.boundary import guideline_choice
from ki_dev.ops.context.blocks import state_turn
from ki_dev.ops.context.contract import TEXTS
from ki_dev.ops.context.guidelines import (
    GuidelineContractError,
    parse_guideline_document,
    render_guideline_block,
    select_guidelines,
    validate_guideline_roles,
)
from ki_dev.ops.context.guidelines_source import load_guidelines
from ki_dev.runner.turns import declared_turns
from tests.guideline_fixtures import (
    SOURCES,
    guideline_data,
    write_guidelines,
)
from tests.turn_helpers import WRITE_STATES, select_for

REPO = Path(__file__).resolve().parents[1]
SOURCE = SOURCES[0]


def _documents():
    return tuple(
        parse_guideline_document(source, guideline_data(f"Q{index}"))
        for index, source in enumerate(SOURCES)
    )


def _ids(sections, source=SOURCE):
    return [s.id for s in sections if s.source == str(source.path)]


@pytest.mark.parametrize("step", WRITE_STATES)
def test_productive_step_selects_common_and_task(step):
    selected = select_for(_documents(), step)
    for source in SOURCES:
        assert _ids(selected, source) == [
            "common",
            "shared",
            f"{step}-task",
        ]

@pytest.mark.parametrize("target", WRITE_STATES)
def test_review_selects_common_task_and_review_of_target(target):
    selected = select_for(_documents(), f"{target}.review")
    for source in SOURCES:
        assert _ids(selected, source) == [
            "common",
            "shared",
            f"{target}-task",
            f"{target}-review",
        ]

def _with_map_common(ids):
    data = guideline_data("Q0")
    for turn in ("write", "review"):
        data["roles"][f"map.{turn}"]["common"] = ids
    return parse_guideline_document(SOURCE, data)

def test_role_common_replaces_source_common():
    documents = (_with_map_common(["shared"]),)
    assert _ids(select_for(documents, "map")) == [
        "shared",
        "map-task",
    ]
    assert _ids(
        select_for(documents, "map.review")
    ) == ["shared", "map-task", "map-review"]

def test_role_common_leaves_other_steps_unchanged():
    documents = (_with_map_common([]),)
    assert _ids(select_for(documents, "graph")) == [
        "common",
        "shared",
        "graph-task",
    ]

def test_role_common_with_unknown_id_is_reference_problem():
    data = guideline_data("Q0")
    data["roles"]["map.write"]["common"] = ["geheim-id"]
    with pytest.raises(GuidelineContractError) as caught:
        parse_guideline_document(SOURCE, data)
    assert caught.value.problems == (
        "roles.map.write.common[0]: unbekannte Abschnitts-ID",
    )

# Festgeschriebene Abschnitts-IDs je Quelle für die implement-Rollen.
IMPLEMENT_IDS = (
    (
        "einleitung", "geltungsbereich", "programmierung-umsetzung",
        "automatisierte-pruefung", "gemeinsame-regeln",
        "funktionen-eine-aufgabe", "programmfluss", "fallbacks",
        "datenregeln", "fehlerbehandlung", "ueberschaubarkeit",
        "modulgrenzen", "eine-quelle", "module-mit-nutzer",
        "ressourcen", "tests-fehlerpfade", "tests-sicherheit",
        "dokumentation-im-code", "docstrings",
    ),
    (
        "einleitung", "sprache", "validierung", "prozesse",
        "ablaeufe", "ausnahmen",
    ),
    (
        "leitlinien-pflege", "beads-lesen", "quellenverweise",
        "rollenrechte", "sitzungsende", "python-pytest",
        "verbrauchsmessung",
    ),
)


@pytest.mark.parametrize(
    ("state", "role"),
    [
        ("implement", "implement.write"),
        ("implement.review", "implement.review"),
    ],
)
def test_implement_roles_select_fixed_ids(
    monkeypatch, state, role
):
    monkeypatch.chdir(REPO)
    flow = load_flow("implement")
    selected = guideline_choice(flow)(state_turn(flow, state))
    assert selected == select_guidelines(load_guidelines(REPO), role)
    assert tuple(
        tuple(_ids(selected, source)) for source in SOURCES
    ) == IMPLEMENT_IDS


@pytest.mark.parametrize(
    "roles",
    [
        ("graph.write", "materialize.write"),
        ("implement.write", "implement.review"),
    ],
)
def test_same_selection_renders_same_block(roles):
    first, second = (
        select_guidelines(load_guidelines(REPO), role) for role in roles
    )
    assert first
    assert [(s.source, s.id) for s in first] == [
        (s.source, s.id) for s in second
    ]
    assert (
        render_guideline_block(first)
        == render_guideline_block(second)
    )


def test_block_format_on_fixture_guidelines():
    selected = select_guidelines(_documents(), "graph.write")
    expected = ["", *lines_of(TEXTS, "guideline-intro")]
    for index, source in enumerate(SOURCES):
        for section_id in ("common", "shared", "graph-task"):
            expected += [
                "",
                f"--- {source.path}#{section_id} ---",
                f"## Q{index} {section_id}\n\n- Q{index}:{section_id}",
            ]
    block = render_guideline_block(selected)
    assert block == "\n".join(expected) + "\n"
    assert render_guideline_block(()) == ""


def test_stages_is_unknown_field():
    data = guideline_data("Q0")
    data["stages"] = {}
    with pytest.raises(GuidelineContractError) as caught:
        parse_guideline_document(SOURCE, data)
    assert caught.value.problems == ("stages: unbekanntes Feld",)


def test_unknown_turn_is_contract_error_with_path():
    data = guideline_data("Q0")
    data["roles"]["implement.missing"] = {"sections": ["common"]}
    document = parse_guideline_document(SOURCE, data)
    flow = load_flow("implement")
    keys = {turn.key for turn in declared_turns(flow)}
    with pytest.raises(GuidelineContractError) as caught:
        validate_guideline_roles(
            (document,), keys - {None}, flow.phases
        )
    assert caught.value.source == SOURCE.path
    assert caught.value.problems == (
        "roles.implement.missing: nicht deklarierter Turn",
    )


def test_unknown_turn_at_the_guideline_boundary(
    tmp_path, monkeypatch, capsys,
):
    write_guidelines(tmp_path)
    data = guideline_data("Q0")
    data["roles"]["implement.missing"] = {"sections": ["common"]}
    data["sections"][0]["text"] = "GEHEIMER REGELTEXT"
    (tmp_path / SOURCE.path).write_text(json.dumps(data))
    monkeypatch.chdir(tmp_path)
    with pytest.raises(Exit) as caught:
        guideline_choice(load_flow("implement"))
    assert caught.value.exit_code == 2
    err = capsys.readouterr().err
    assert str(SOURCE.path) in err
    assert "roles.implement.missing" in err
    assert "GEHEIMER" not in err


def test_declared_keys_include_edge_turns():
    keys = {turn.key for turn in declared_turns(load_flow("implement"))}
    assert {
        "implement.write", "implement.review", "implement.again",
    } <= keys


def test_roles_follow_each_phase_and_template_key(
    tmp_path, monkeypatch
):
    raw = read_raw("graph")
    phase = raw["phase"][0]
    phase["id"] = "alpha"
    phase["next"] = "beta"
    second = {**phase, "id": "beta", "next": "finished"}
    # Gleiches Template für beide Turns: der Schlüssel zählt.
    phase["template"] = {
        **phase["template"], "review": phase["template"]["write"],
    }
    raw["phase"] = [phase, second]
    raw["start"] = "alpha"
    flow = parse_flow(raw)
    assert flow.state("alpha").operations[0].turn.key == "alpha.write"
    assert (
        flow.state("alpha.review").operations[0].turn.key
        == "alpha.review"
    )
    write_guidelines(tmp_path)
    for index, source in enumerate(SOURCES):
        data = guideline_data(f"Q{index}")
        data["roles"] = {
            "alpha.write": {"sections": ["graph-task"]},
            "alpha.review": {"common": [], "sections": []},
            "beta.write": {"sections": ["map-task"]},
        }
        (tmp_path / source.path).write_text(json.dumps(data))
    monkeypatch.chdir(tmp_path)
    # Der Start ändert die Zuordnung anderer Zustände nicht.
    choose = guideline_choice(replace(flow, start="beta"))
    assert _ids(choose(state_turn(flow, "alpha"))) == [
        "common", "shared", "graph-task",
    ]
    assert choose(state_turn(flow, "alpha.review")) == ()
    assert _ids(choose(state_turn(flow, "beta"))) == [
        "common", "shared", "map-task",
    ]
    assert choose(state_turn(flow, "beta.review")) == ()


@pytest.mark.parametrize("review", [False, True])
def test_handoff_ends_with_role_block(tmp_path, monkeypatch, review):
    from tests.fake_bd_command import BdScript
    from tests.turn_helpers import handoff_of, write_done

    write_guidelines(tmp_path)
    (tmp_path / "pyproject.toml").write_text(
        "[tool.ki-dev.handoff.preflight]\ncorrections = []\n"
        "[[tool.ki-dev.handoff.preflight.checks]]\n"
        'name = "ok"\nargv = ["python", "-c", "pass"]\n'
        "timeout_s = 10\n"
    )
    bead = {
        "id": "x-1", "title": "Auftrag", "description": "Text",
        "design": "Design", "acceptance_criteria": "1. [error] AC",
    }
    fake = BdScript(tmp_path, stdout=json.dumps([bead]))
    fake.install(monkeypatch)
    monkeypatch.chdir(tmp_path)
    result = (
        write_done("implement") if review else handoff_of("implement")
    )
    assert result.exit_code == 0, result.text
    role = "implement.review" if review else "implement.write"
    block = render_guideline_block(
        select_guidelines(load_guidelines(tmp_path), role)
    )
    assert result.text[result.text.index("\nLEITLINIEN"):] == block
    assert ("Q0:implement-review" in block) is review


def test_phase_without_turns_still_rejects_role():
    data = guideline_data("Q0")
    data["roles"] = {"silent.write": {"sections": []}}
    document = parse_guideline_document(SOURCE, data)
    with pytest.raises(GuidelineContractError) as caught:
        validate_guideline_roles((document,), set(), ("silent",))
    assert caught.value.problems == (
        "roles.silent.write: nicht deklarierter Turn",
    )


def test_mixed_unknown_field_keys_are_contract_diagnoses():
    data = guideline_data("Q0")
    data.update({-1: "GEHEIM", "extra": "GEHEIM"})
    with pytest.raises(GuidelineContractError) as caught:
        parse_guideline_document(SOURCE, data)
    assert caught.value.source == SOURCE.path
    assert caught.value.problems == (
        "[-1]: unbekanntes Feld; extra: unbekanntes Feld",
    )


def test_edge_turn_selects_its_own_role(tmp_path, monkeypatch):
    from ki_dev.handoff.package import load_package_ops
    from ki_dev.handoff.rendering import Rendering
    from ki_dev.ops.context.bead_input import BeadInput

    flow = _flow_with_edge_guidelines("graph")
    edge = flow.candidates("graph.correction", "done")[0]
    assert edge.turn.key == "graph.again"
    write_guidelines(tmp_path)
    for index, source in enumerate(SOURCES):
        data = guideline_data(f"Q{index}")
        data["roles"]["graph.again"] = {
            "common": [], "sections": ["graph-task"],
        }
        data["roles"]["graph.review"] = {
            "common": [], "sections": ["graph-review"],
        }
        (tmp_path / source.path).write_text(json.dumps(data))
    monkeypatch.chdir(tmp_path)
    issue = BeadInput(
        id="x-1", title="Titel", description="Text",
        source_refs=["a.md#L1-L2"],
    )
    rendering = Rendering(
        lambda: issue, flow, load_package_ops(flow),
        guideline_choice(flow),
    )
    text = rendering.text(
        edge.target, {}, [edge], guards=frozenset(), relay=True
    )
    assert _ids(rendering.subject.guidelines) == ["graph-task"]
    assert "Q0:graph-task" in text
    assert "Q0:graph-review" not in text


def _flow_with_edge_guidelines(name):
    from ki_dev.flow.model import with_pattern_catalog
    from ki_dev.flow.templates import SHIPPED

    raw = with_pattern_catalog(read_raw(name), SHIPPED)
    for pattern in raw["pattern"].values():
        for edge in pattern.get("transition", []):
            if edge.get("template") == "@again":
                edge["context"].append({"use": "guidelines"})
    return parse_flow(raw)


@pytest.mark.parametrize(
    "phase", ["map", "graph", "materialize", "implement"]
)
def test_again_handoff_ends_with_again_block(
    tmp_path, monkeypatch, phase
):
    from ki_dev.handoff.package import load_package_ops
    from ki_dev.handoff.rendering import Rendering
    from ki_dev.ops.context.bead_input import BeadInput

    write_guidelines(tmp_path)
    monkeypatch.chdir(tmp_path)
    flow = _flow_with_edge_guidelines(phase)
    edge = flow.candidates(f"{phase}.correction", "done")[0]
    issue = BeadInput(
        id="x-1", title="Titel", description="Text",
        design="Entwurf", acceptance_criteria="1. [error] AC",
        source_refs=["a.md#L1-L2"],
    )
    rendering = Rendering(
        lambda: issue, flow, load_package_ops(flow),
        guideline_choice(flow),
    )
    text = rendering.text(
        f"{phase}.review", {}, [edge], guards=frozenset(), relay=True
    )
    selected = select_guidelines(
        load_guidelines(tmp_path), f"{phase}.again"
    )
    assert selected
    assert rendering.subject.guidelines == selected
    assert text.endswith(render_guideline_block(selected))
