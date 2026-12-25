"""Bindet Felder und Kontextbausteine und prüft die Basisgrenze.

Felder und Bausteine eines Ablaufs liefert ``PLUG`` seines Ops-Moduls
(:class:`~ki_dev.runner.turns.Plug`), sonst :data:`PLUG` des Gerüsts.
"""

from __future__ import annotations

from collections.abc import Sequence

from ki_dev.flow.model import Flow, FlowError, Operation, Turn
from ki_dev.flow.package import import_ops
from ki_dev.handoff.package import PackageOps, load_package_ops
from ki_dev.handoff.package_functions import module_location
from ki_dev.handoff_limit import BaseLimit, check_base_length
from ki_dev.ops.checks.preflight_config import CONFIG_TABLE, CommandSpec
from ki_dev.ops.context.bead_input import (
    BeadInput,
    BeadInputInvalidError,
    criteria_form,
    validate_bead_input,
)
from ki_dev.ops.context.blocks import (
    BLOCKS,
    FIELDS,
    OUTSIDE_BASE,
    base_fields,
)
from ki_dev.ops.context.criteria_checks import criteria_without_checks
from ki_dev.ops.context.turn_input import TurnInput
from ki_dev.runner.start_checks import CheckSource
from ki_dev.runner.turns import Plug, bind_turns, render_turn

PLUG = Plug(FIELDS, BLOCKS)
MISSING_RECHECK = "Ablauf nutzt checks.recheck, Profil ohne [recheck]"
PROFILE_REMEDY = (
    "Das Profil gilt ab Start: Eintrag im Profil ergänzen und einen "
    "neuen Lauf starten, oder das Kriterium anpassen"
)
PYPROJECT_REMEDY = (
    f"Eintrag in [{CONFIG_TABLE}.checks] ergänzen oder das Kriterium "
    "anpassen, dann resume"
)


def bind_flow(flow: Flow) -> None:
    """Ablauf und eingesteckte Felder und Bausteine passen; Übergaben
    sind wie beim Ausführer die Operationen ohne Bindung."""
    used = {
        operation.do
        for state in flow.states.values()
        for operation in state.operations
    }
    bind_turns(flow, flow_plug(flow), used - set(flow.bindings))
    _check_model_tiers(flow)


def _check_model_tiers(flow: Flow) -> None:
    """Wer die Modellstufe verlangt, braucht ihr Vokabular."""
    if flow.model_tiers:
        return
    for state in flow.states.values():
        if any("model_tier" in op.require for op in state.operations):
            raise FlowError(
                f"{flow.name}.toml: state {state.id}: "
                "require model_tier ohne model_tiers"
            )


def bind_package(flow: Flow) -> PackageOps:
    """Paket eines Ablaufs laden und binden: die einzige Stelle für
    beides, bevor ein Befehl liest oder schreibt. Fehler bleiben
    :class:`FlowError`."""
    ops = load_package_ops(flow)
    bind_flow(flow)
    return ops


def flow_plug(flow: Flow) -> Plug[TurnInput]:
    """``PLUG`` des Ops-Moduls; ein Ablauf ohne Ops-Modul oder ein
    Modul ohne ``PLUG`` nutzt den des Gerüsts. Ein vorhandener Wert,
    der kein :class:`Plug` ist, ist ein Ladefehler."""
    if flow.ops is None:
        return PLUG
    module = import_ops(flow)
    if not hasattr(module, "PLUG"):
        return PLUG
    if not isinstance(module.PLUG, Plug):
        raise FlowError(
            f"{flow.name}.toml: ops-Modul {flow.ops} "
            f"({module_location(module)}): PLUG ist kein Plug "
            "(ki_dev.runner.turns)"
        )
    return module.PLUG


def require_valid(
    issue: BeadInput,
    flow: Flow,
    state: str,
    checks: Sequence[CommandSpec] | None = None,
    missing_recheck: bool = False,
    source: CheckSource | None = None,
) -> None:
    """Formal unvollständige Beads lehnt jede erste Übergabe ab: der
    Ablauf nennt am Zustand die Bead-Felder (``require``), der
    Baustein ``criteria`` verlangt zerlegbare Abnahmekriterien.
    Mit ``checks`` (``None``: nicht prüfen) braucht zudem jeder
    Befehl in den Kriterien einen passenden Prüfeintrag. Befunde zu
    Prüfeinträgen schließt genau ein Ausweg nach ihrer ``source``."""
    operation = _turn_operation(flow, state)
    problems = validate_bead_input(
        issue,
        operation.require,
        criteria="criteria" in operation.context,
        model_tiers=flow.model_tiers,
    )
    if not problems and flow.criteria_markers:
        problems = criteria_form(issue, flow.criteria_markers)
    uncovered: tuple[str, ...] = ()
    if not problems and checks is not None:
        uncovered = problems = criteria_without_checks(issue, checks)
    if missing_recheck:
        problems = (*problems, MISSING_RECHECK)
    if uncovered or missing_recheck:
        problems = (*problems, _remedy(missing_recheck, source))
    if problems:
        raise BeadInputInvalidError(
            problems, issue.id, flow.model_tiers
        )


def _remedy(missing_recheck: bool, source: CheckSource | None) -> str:
    """Ausweg für fehlende Prüfeinträge: Profil und ``[recheck]``
    gelten ab Start, die Projekttabelle liest resume neu."""
    if missing_recheck or source != "pyproject":
        return PROFILE_REMEDY
    return PYPROJECT_REMEDY


def hand_over(
    flow: Flow,
    turn: Turn | None,
    subject: TurnInput,
    base_limit: BaseLimit | None = None,
) -> str:
    """Übergabe aus ihrer Deklaration; die Grenze gilt nur für die
    Basis (``None``: ungeprüft), nie für Bericht, Vorlaufbefund der
    Korrektur und Leitlinien."""
    if turn is None:
        raise FlowError(
            f"{flow.name}.toml: der Halt bestimmt keine Übergabe"
        )
    rendered = render_turn(flow, turn, subject, flow_plug(flow))
    if base_limit is not None:
        check_base_length(
            rendered.text(OUTSIDE_BASE),
            base_limit,
            base_fields(subject, turn.context),
        )
    return rendered.text()


def _turn_operation(flow: Flow, state: str) -> Operation:
    """Die Operation des Zustands, die seine Übergabe trägt."""
    for operation in flow.state(state).operations:
        if operation.turn is not None:
            return operation
    raise FlowError(
        f"{flow.name}.toml: {state} hat keine Übergabevorlage"
    )
