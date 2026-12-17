"""Eingabe der Felder und Kontextbausteine einer Übergabe.

Gerüst und Paket lesen dieselbe Eingabe: Felder und Bausteine des
Gerüsts (:mod:`ki_dev.ops.context.blocks`) ebenso wie eigene eines
Pakets, das ``PLUG`` in seinem Ops-Modul ausweist.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from ki_dev.flow.model import Flow, FlowError
from ki_dev.ops.checks.preflight import PreflightReport
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.context.checks import CheckList
from ki_dev.ops.context.guidelines import GuidelineSection
from ki_dev.ops.context.source_refs import ResolvedRef
from ki_dev.review_decision import ReviewVerdict


class MissingTurnData(FlowError):
    """Einer Übergabe fehlen Laufdaten, die ihr Ablauf nicht als
    Eingabe deklariert (daher ohne Herkunft)."""

    def __init__(self, name: str) -> None:
        super().__init__(f"Übergabe braucht {name}")
        self.name = name


@dataclass(frozen=True)
class TurnInput:
    """Alles, was Felder und Bausteine einer Übergabe brauchen.

    ``state`` und ``events`` wählen die Folgeschritte: die Kanten, die
    aus ``state`` führen, bei ``events`` nur die dieser Ereignisse.
    ``guards`` nennt die geltenden Wächter, nach denen unter mehreren
    Kanten desselben Ereignisses gewählt wird. ``relay`` ist wahr, wenn
    ein Mensch als Bote die Übergabe überbringt (Adapter manual); nur
    dann gehen die Texte an den Boten mit. ``subagents_locked`` ist
    wahr, wenn der Executor Unter-Agenten technisch sperrt; dann
    entfällt die Bitte, keine zu starten. ``data`` sind die
    Laufdaten bei der Übergabe, etwa Felder, die eine Paket-Op neben
    ``event`` zurückgab; eigene Bausteine eines Pakets lesen daraus.
    ``sources`` sind die aufgelösten ``source_refs`` des Vorgangs für
    den Empfänger. ``decision_text`` ist die Entscheidung des Menschen
    aus der Antwort am Halt, die zur Folgeübergabe führte;
    ``decision_state`` ist dieser Halt.
    ``flow_limits`` sind die aufgelösten Ablaufgrenzen des Laufs
    (``limits.flow``); ohne Lauf leer."""

    issue: BeadInput
    flow: Flow
    state: str
    relay: bool = field(kw_only=True)
    subagents_locked: bool = field(kw_only=True)
    events: tuple[str, ...] | None = None
    guidelines: Sequence[GuidelineSection] = ()
    reading_hint: str | None = None
    report: PreflightReport | None = None
    feedback: str | None = None
    feedback_limit: int | None = None
    decision_text: str | None = None
    decision_state: str | None = None
    review_detail_limit: int | None = None
    finding: str | None = None
    pass_allowed: bool = True
    attempt: str | None = None
    verdict: ReviewVerdict | None = None
    preflight_args: Mapping[str, str] = field(default_factory=dict)
    preflight_skip: Mapping[str, str] = field(default_factory=dict)
    guards: frozenset[str] = frozenset()
    checks: CheckList | None = None
    data: Mapping[str, object] = field(default_factory=dict)
    sources: tuple[ResolvedRef, ...] = ()
    flow_limits: Mapping[str, object] = field(default_factory=dict)
