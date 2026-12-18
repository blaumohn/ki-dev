"""Abnahmekriterien werden nicht ausgelegt: der Umsetzer meldet
blocked mit Frage, der Reviewer gibt für eine Auslegung kein PASS."""

from pathlib import Path

import pytest

from ki_dev.flow.templates import text
from ki_dev.ops.context.bead_input import BeadInput
from tests.turn_helpers import render_base_handoff, render_repair_turn

REPO = Path(__file__).resolve().parents[1]
PACKAGE = REPO / "workflows" / "schichten"
WORKER_RULE = (
    "Ist ein Abnahmekriterium mehrdeutig, nur durch Auslegung oder "
    "wörtlich nur außerhalb des Umfangs erfüllbar: nicht auslegen, "
    "sondern blocked mit konkreter Frage im feedback melden und "
    "aufhören."
)
REVIEW_RULE = (
    "Eine gemeldete Auslegung eines Kriteriums ist decision, nie PASS."
)
ISSUE = BeadInput(
    id="x-1", title="Kurz", description="A", design="D",
    acceptance_criteria="1. [error] F", source_refs=["a.md#L1-L2"],
)


def test_implement_handoff_holds_worker_rule_once():
    handoff = render_base_handoff(ISSUE, "implement", relay=False)
    assert handoff.count(WORKER_RULE) == 1


def test_repair_after_red_preflight_holds_worker_rule_once():
    handoff = render_repair_turn(ISSUE, "lint rot", 600, None)
    assert handoff.count(WORKER_RULE) == 1


def test_implement_review_holds_review_rule_once():
    handoff = render_base_handoff(
        ISSUE, "implement.review", relay=False
    )
    assert handoff.count(REVIEW_RULE) == 1
    assert REVIEW_RULE in handoff.splitlines()


@pytest.mark.parametrize("phase", ["map", "graph", "materialize"])
def test_other_write_handoffs_hold_neither_rule(phase):
    handoff = render_base_handoff(ISSUE, phase, relay=False)
    assert WORKER_RULE not in handoff
    assert REVIEW_RULE not in handoff


@pytest.mark.parametrize(
    ("template", "rule"),
    [
        ("role-implement", WORKER_RULE),
        ("repair-head", WORKER_RULE),
        ("review-implement", REVIEW_RULE),
    ],
)
def test_schichten_template_holds_rule_once(template, rule):
    content = text("schichten", template, PACKAGE)
    assert content.splitlines().count(rule) == 1


def test_schichten_review_takes_command_rule_from_placeholder():
    content = text("schichten", "review-implement", PACKAGE)
    assert content.count("${rules}") == 1
    for ban in (
        "Starte selbst keine", "starte selbst keine",
        "Formatter, Linter", "Prüfwerkzeuge", "Tests zu starten",
    ):
        assert ban not in " ".join(content.split())
