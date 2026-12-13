"""Abläufe auf dem Review-Muster (map, graph, materialize,
implement): Gültigkeit, Erreichbarkeit, Läufe.

Jede Tabelle ist endlich; deshalb wird die Erreichbarkeit des Endes
erschöpfend geprüft. Hypothesis simuliert Agentenausgaben (Befundlisten
und beliebige Ereignisfolgen) und prüft die Bedeutung der Klassen und
die Rückkehr jedes Laufs zum Ende.
"""

from __future__ import annotations

import copy
import re

import pytest
from hypothesis import given
from hypothesis import strategies as st

from ki_dev.cli import main
from ki_dev.flow.model import (
    PASS,
    FlowError,
    parse_flow,
    reaching_final,
    read_raw,
    with_pattern_catalog,
)
from ki_dev.flow.pattern import expand
from ki_dev.flow.review_flow import ReviewFlow, load_review_flow
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.context.blocks import next_step_lines
from ki_dev.runner import cli
from tests.turn_helpers import (
    HANDOFF_STATES,
    REVIEW_STATES,
    WRITE_STATES,
    phase_flow,
    render_handoff,
)

NAMES = ("map", "graph", "materialize", "implement")
FLOWS = {name: load_review_flow(name) for name in NAMES}
FLOW = FLOWS["implement"]
A = FLOW.flow
END = A.final[0]
CLASSES = list(A.priority)
# Ereignisse, mit denen ein Lauf vorankommt: Review besteht, Schreiber
# ist fertig, Mensch nimmt an, neue Quelle ist importiert.
PROGRESS = (
    "PASS", "done", "checks_passed", "accept", "imported",
    "frozen", "history_finalized", "final_ok", "integrated",
    "reverify", "rebased",
)


def _raw(name: str = "implement") -> dict:
    """Expandierter Ablauf als Rohdaten: die Mutationen prüfen das
    flache Format, das der Lader nach den Mustern prüft."""
    return expand(
        with_pattern_catalog(read_raw(name)), f"{name}.toml"
    )


@pytest.mark.parametrize("name", NAMES)
def test_shipped_table_is_valid_and_complete(name):
    flow = FLOWS[name].flow
    phase = flow.start
    assert flow.final == (
        ("finished", "error") if FLOWS[name].binds("git.freeze")
        else ("finished",)
    )
    for suffix in ("", ".review", ".correction", ".decision"):
        assert f"{phase}{suffix}" in flow.states
    assert {"source", "finished"} <= set(flow.states)


@pytest.mark.parametrize("name", NAMES)
def test_every_state_reaches_the_end_exhaustively(name):
    flow = FLOWS[name].flow
    assert reaching_final(flow) == set(flow.states)


@pytest.mark.parametrize("name", NAMES)
def test_new_source_starts_again_at_the_existing_map(name):
    (transition,) = FLOWS[name].outgoing("source")
    assert transition.target == "finished"
    assert "ki-dev -f map start KARTE" in transition.hint
    assert "Sitzung als Quelle" in transition.hint
    assert "keine zweite" in transition.hint


def test_catalog_part_must_not_be_overridden():
    raw = read_raw("map")
    raw["final"] = ["finished"]
    with pytest.raises(FlowError, match="final: finished steht schon"):
        parse_flow(raw)


@pytest.mark.parametrize("state", HANDOFF_STATES)
def test_every_handoff_ends_with_its_flow_hint(state):
    issue = BeadInput(
        id="x-1",
        title="T",
        description="D",
        design="De",
        acceptance_criteria="1. AC\n2. [error] Fehlerfall",
        source_refs=["a.md"],
        model_tier="mittel",
    )
    text = render_handoff(issue, state, relay=True)
    assert text.rstrip().endswith(
        "\n".join(next_step_lines(phase_flow(state).flow, state, "x-1"))
    )
    marker = "Befundklassen, stärkste zuerst:"
    assert (marker in text) is (state in REVIEW_STATES)


@pytest.mark.parametrize("phase", WRITE_STATES)
def test_review_states_are_the_review_of_their_phase(phase):
    flow = phase_flow(phase).flow
    reviews = [s.id for s in flow.states.values() if s.kind == "review"]
    assert reviews == [f"{p}.review" for p in flow.phases]


def test_hint_inserts_bead_and_lists_session_answers():
    graph = FLOWS["graph"]
    # Wächter einer ersten Runde: Runden und Versuche übrig.
    lines = next_step_lines(
        graph.flow, "graph.review", "b-7",
        guards=frozenset({"rounds_left", "attempts_left"}),
    )
    assert lines[0].startswith("Hinweis für den Menschen: Zustand")
    assert "laut graph.toml" in lines[0]
    assert len(lines) == 5  # PASS und die drei Befundklassen
    assert "answer →" not in "\n".join(lines)
    assert "fix → graph.review" not in "\n".join(lines)
    assert "`ki-dev -f materialize start b-7`" in "\n".join(
        lines
    )
    assert "{bead}" not in "\n".join(lines)


# --- ungültige Tabellen ---------------------------------------------


def _edge(raw, source, event) -> tuple[int, dict]:
    return next(
        (index, t)
        for index, t in enumerate(raw["transition"])
        if (t["source"], t["event"]) == (source, event)
    )


def _drop_transition(raw, source, event):
    raw["transition"] = [
        t
        for t in raw["transition"]
        if not (t["source"] == source and t["event"] == event)
    ]


def _mutations():
    def unknown_target(raw):
        raw["transition"][0]["target"] = "nirgends"

    def missing_review_event(raw):
        _drop_transition(raw, "implement.review", "source")

    def dead_end(raw):
        # Beide Ausgänge führen nur noch zur Korrektur zurück.
        for edge in raw["transition"]:
            if (edge["source"] == "implement.correction"
                    and edge["event"] == "blocked"):
                edge["target"] = "implement.correction"
        _drop_transition(raw, "implement.correction", "done")
        raw["transition"].append(
            {
                "source": "implement.correction",
                "event": "done",
                "target": "implement.correction",
                "hint": "x",
            }
        )

    def extra_key(raw):
        raw["unbekannt"] = 1

    def bad_verdict(raw):
        raw["finding_class"]["fix"]["verdict"] = "FAIL"

    def effect_missing(raw):
        del raw["finding_class"]["fix"]["effect"]

    def effect_empty(raw):
        raw["finding_class"]["fix"]["effect"] = ""

    def effect_blank(raw):
        raw["finding_class"]["fix"]["effect"] = "   "

    def pass_effect_missing(raw):
        del raw["pass_effect"]

    def pass_effect_without_classes(raw):
        del raw["finding_class"], raw["priority"]
        raw.pop("review_question", None)

    def duplicate_state(raw):
        raw["state"].append(dict(raw["state"][0]))

    def precedence_mismatch(raw):
        raw["priority"] = ["fix", "source"]

    def duplicate_transition(raw):
        _, edge = _edge(raw, "implement", "done")
        raw["transition"].append(dict(edge))

    def unknown_event(raw):
        raw["transition"][0]["event"] = "vielleicht"

    def end_with_exit(raw):
        raw["transition"].append(
            {
                "source": "finished",
                "event": "done",
                "target": "implement",
                "hint": "x",
            }
        )

    def unknown_guard(raw):
        raw["transition"][0]["cond"] = ["irgendwas"]

    def unguarded_before_guarded(raw):
        index, edge = _edge(raw, "implement", "done")
        raw["vocabulary"]["guards"].append("irgendwas")
        raw["transition"].insert(
            index + 1, dict(edge, cond=["irgendwas"])
        )

    def history_outside_wait(raw):
        raw["transition"][0]["target"] = "@history"

    def unknown_kind(raw):
        raw["state"][0]["kind"] = "traeumen"

    return [
        (
            unknown_guard,
            "transition.0.cond: unbekannte Wächter irgendwas",
        ),
        (
            unguarded_before_guarded,
            "doppelter Übergang implement bei done",
        ),
        (history_outside_wait, "@history nur aus kind wait"),
        (unknown_kind, "state implement: unbekannte kind traeumen"),
        (unknown_target, "transition.0.target: unbekannter Zustand"),
        (
            missing_review_event,
            "implement.review: fehlende Ereignisse source",
        ),
        (dead_end, "Sackgasse"),
        (extra_key, "$: additionalProperties"),
        (bad_verdict, "finding_class.fix.verdict: enum"),
        (effect_missing, "finding_class.fix: required"),
        (effect_empty, "finding_class.fix.effect"),
        (effect_blank, "finding_class.fix.effect"),
        (pass_effect_missing, "pass_effect: dependentRequired"),
        (
            pass_effect_without_classes,
            "finding_class: dependentRequired",
        ),
        (duplicate_state, ".id: doppelt (implement)"),
        (precedence_mismatch, "priority: muss genau die Befundklassen"),
        (duplicate_transition, "doppelter Übergang implement bei done"),
        (unknown_event, "unbekanntes Ereignis vielleicht"),
        (end_with_exit, "Ende ohne Übergänge"),
    ]


@pytest.mark.parametrize(
    ("mutate", "message"),
    _mutations(),
    ids=lambda value: getattr(value, "__name__", "msg"),
)
def test_invalid_table_is_rejected_with_location(mutate, message):
    raw = copy.deepcopy(_raw())
    mutate(raw)
    with pytest.raises(FlowError, match=_escaped(message)):
        parse_flow(raw)


def _escaped(text: str) -> str:
    return re.escape(text)


# --- simulierte Agentenausgaben -------------------------------------


@given(st.lists(st.sampled_from(CLASSES)))
def test_review_event_and_verdict_follow_precedence(findings):
    event = A.strongest(findings)
    if not findings:
        assert event == PASS
        assert A.verdict(event) == PASS
        return
    assert event == next(c for c in A.priority if c in findings)
    needs_human = any(
        A.finding_classes[c].verdict == "NEEDS_DECISION"
        for c in findings
    )
    assert (A.verdict(event) == "NEEDS_DECISION") is needs_human


@given(st.lists(st.integers(min_value=0, max_value=50), max_size=60))
def test_random_walk_ends_once_agents_make_progress(choices):
    """Beliebige Ereignisse (auch source, fix, preflight_failed), danach
    nur noch Fortschritt: Jeder Lauf erreicht finished, und jeder Weg
    über source endet (neuer Lauf map)."""
    state = A.start
    for choice in choices:
        if state in A.final:
            return
        options = FLOW.outgoing(state)
        transition = options[choice % len(options)]
        if transition.source == "source":
            assert transition.target == END
        state = transition.target
    for _ in range(len(A.states)):
        if state in A.final:
            return
        state = _progress(state)
    assert state in A.final


def _progress(state: str) -> str:
    """Fortschritt: je Ereignis die erste Kante (Dateireihenfolge), also
    die mit erfüllten Wächtern (vollständiger Vorlauf, Stand
    unverändert)."""
    events: dict[str, str] = {}
    for t in FLOW.outgoing(state):
        events.setdefault(t.event, t.target)
    for event in PROGRESS:
        if event in events:
            return events[event]
    raise AssertionError(f"kein Fortschritt aus {state}")


def test_unknown_class_or_event_is_visible():
    with pytest.raises(FlowError, match="unbekannte Befundklasse"):
        A.strongest(["vielleicht"])
    with pytest.raises(FlowError, match="kein Review-Ereignis"):
        A.verdict("done")
    with pytest.raises(FlowError, match="unbekannter Zustand"):
        next_step_lines(A, "nirgends", "x")


def test_renderer_uses_the_flow_it_is_given():
    """Die Tabelle ist ausdrückliche Eingabe des Renderers: eine andere
    Tabelle ändert den Hinweis ohne globale Eingriffe."""
    raw = copy.deepcopy(_raw())
    for transition in raw["transition"]:
        if transition["source"] == "implement":
            transition["hint"] = "EIGENER-BEFEHL {bead}"
    other = ReviewFlow(parse_flow(raw))
    issue = BeadInput(
        id="x-1",
        title="T",
        description="D",
        design="De",
        acceptance_criteria="1. AC\n2. [error] Fehlerfall",
        source_refs=["a.md"],
    )
    text = render_handoff(issue, "implement", flow=other, relay=True)
    assert "EIGENER-BEFEHL x-1" in text
    assert "EIGENER-BEFEHL" not in render_handoff(issue, "implement",
        relay=True,
    )


def test_cli_reports_invalid_table_at_its_boundary(
    monkeypatch, tmp_path, capsys
):
    """Ein ungültiger Ablauf endet vor jedem Beads-Zugriff (Exit 2)."""
    raw = (tmp_path / "kaputt.toml")
    raw.write_text('name = "kaputt"\n', encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        cli,
        "read_issue",
        lambda *_: pytest.fail("Bead gelesen trotz ungültiger Tabelle"),
    )
    with pytest.raises(SystemExit) as raised:
        main(["-f", "./kaputt.toml", "start", "x-1"])
    assert raised.value.code == 2
    assert "Ablauffehler" in capsys.readouterr().err
