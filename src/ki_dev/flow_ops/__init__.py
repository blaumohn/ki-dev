"""Ops der Ablaufpakete: was ``ki-dev -f NAME`` für einen Ablauf tut.

Ein Ablauf nennt in ``ops`` das Modul, das seine Operationen umsetzt:
``./PFAD`` relativ zur Ablaufdatei (Paket außerhalb des Gerüsts) oder
einen Modulnamen.
Das Modul stellt ``commands(flow, path)`` bereit: eine Typer-Anwendung
mit den Befehlen des Pakets. Der erste Befehl ist der Standard
(``ki-dev -f implement BEAD`` = ``… start BEAD``). Ein Modul nur mit
Funktionen (weder ``commands`` noch ``package_ops``) erhält die
Befehle des Gerüsts (Standard-Paketvertrag).

Diese Schicht liegt über Ausführer, Ops-Bausteinen und Adaptern; sie
steckt zusammen, was ein Paket braucht.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Protocol

import typer

from ki_dev.flow.model import Flow, FlowError
from ki_dev.flow.package import import_ops


class FlowOps(Protocol):
    def commands(self, flow: Flow, path: Path) -> typer.Typer: ...


def load_ops(
    flow: Flow,
    path: Path,
    default: Callable[[Flow, Path], typer.Typer] | None = None,
) -> typer.Typer:
    """Befehle des Pakets; ein Ablauf ohne ``ops`` ist nur Daten.
    ``default`` sind die Befehle des Gerüsts für ein Modul nur mit
    Funktionen; der Aufrufer steckt sie ein (kein Importzyklus über
    ``ki_dev.runner.cli``). Ohne ``default`` braucht ein Modul
    ``commands``."""
    if flow.ops is None:
        raise FlowError(
            f"{path}: kein ops-Modul; der Ablauf ist nur Daten "
            f"(ki-dev flow show {flow.name})"
        )
    module = import_ops(flow)
    commands = getattr(module, "commands", None)
    # Ein nicht aufrufbares package_ops meldet der Paketlader
    # (ki_dev.step.package) mit Datei und Namen.
    factory = getattr(module, "package_ops", None)
    if commands is None and not callable(factory):
        commands = default
    if not callable(commands):
        raise FlowError(
            f"{path}: ops-Modul {flow.ops} ohne commands(flow, path); "
            "seine Ops gelten nur für `ki-dev -f NAME step`"
        )
    return commands(flow, path)
