"""Erkennung der ki-dev-Übergaben als Anfang einer Nachricht."""

from __future__ import annotations

from string import Template

import pytest

from ki_dev.flow.model import load_flow
from ki_dev.flow.templates import SHIPPED, text
from ki_dev.runner.turns import declared_turns
from ki_dev.utterances import is_machine

OWN = (
    "ich moechte dass der lauf nach der dritten runde anhaelt und "
    "der mensch entscheidet, nicht der agent"
)


def handoff_templates():
    """Vorlagen, mit denen die mitgelieferten Abläufe Übergaben
    beginnen, unabhängig von der Auswahlregel des Moduls bestimmt."""
    found = set()
    for resource in SHIPPED.iterdir():
        if not resource.name.endswith(".toml"):
            continue
        flow = load_flow(resource.name.removesuffix(".toml"))
        found |= {
            (flow.templates, t.template) for t in declared_turns(flow)
        }
        found |= {
            (flow.templates, op.template)
            for state in flow.states.values()
            for op in state.operations
            if op.template is not None
        }
    return sorted(found)


class AnyValue(dict):
    """Jeder Platzhalter erhält einen gültigen Wert (Runde ist eine
    Zahl)."""

    def __missing__(self, key):
        return "1"


@pytest.mark.parametrize("flow, name", handoff_templates())
def test_every_handoff_template_is_a_machine_start(flow, name):
    handoff = Template(text(flow, name)).substitute(AnyValue())
    assert is_machine(handoff)
    assert is_machine("\n  " + handoff)


@pytest.mark.parametrize(
    "handoff",
    [
        "Bauauftrag fuer Lauf r1, Runde 1.\nArbeitsverzeichnis: /tmp",
        "Unabhaengiger Review fuer Lauf r1, Runde 1.\n"
        "Arbeitsverzeichnis: /tmp",
    ],
    ids=["work", "review"],
)
def test_handoff_from_older_runs_is_a_machine_start(handoff):
    assert is_machine(handoff)
    assert is_machine("\n  " + handoff)


def test_handoff_templates_cover_all_roles():
    names = {name for _, name in handoff_templates()}
    assert {"role-implement", "review-map", "again-graph"} <= names


@pytest.mark.parametrize(
    "message",
    [
        OWN,
        "schritt: implement ist zu gross",
        "Empfänger sind wir alle",
        "Bauauftrag fuer morgen",
    ],
)
def test_own_text_is_not_a_machine_start(message):
    assert not is_machine(message)
