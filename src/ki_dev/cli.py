"""Kommandozeile fuer ki-dev.

``ki-dev -f NAME …`` fährt ein Ablaufpaket (wie ``make -f``): NAME wird
gesucht (:mod:`ki_dev.flow.package`), das ``ops``-Modul des Ablaufs
liefert die Befehle. Die übrigen Befehle sind Werkzeuge daneben.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import NoReturn

import typer
from rich.console import Console
from rich.text import Text

from ki_dev.flow.model import FlowError, load_flow_file
from ki_dev.flow.package import find_flow
from ki_dev.flow_cli import app as flow_app
from ki_dev.flow_ops import load_ops
from ki_dev.planning_cli import app as planning_app
from ki_dev.runner.cli import commands as framework_commands
from ki_dev.session_cli import app as session_app
from ki_dev.step.cli import step_app, step_forms

FILE_OPTIONS = ("-f", "--file")
STEP = "step"
_HELP_WORDS = ("--help", "-h")

errors = Console(stderr=True, soft_wrap=True)

app = typer.Typer(
    help=(
        "ki-dev - deklarative Abläufe, ein Ausführer, austauschbare "
        "Agentenadapter."
    ),
    epilog=(
        "Abläufe: ki-dev -f NAME [BEFEHL] … sucht ./NAME.toml, "
        "$KI_DEV_FLOW_PATH, dann das mitgelieferte Paket. "
        "Beispiel: ki-dev -f implement start BEAD --profile p.toml; "
        "ein Turn mit dem Executor manual: "
        "ki-dev -f NAME step BEAD ZUSTAND [ZUSTAND=DATEI …]"
    ),
    no_args_is_help=True,
    add_completion=False,
)
app.add_typer(flow_app, name="flow")
app.add_typer(planning_app, name="planning")
app.add_typer(session_app, name="session")
app.command("step")(step_forms)


@app.command("config")
def config() -> None:
    """Konfigurationsorte der ki-dev-Befehle auflisten.

    Bezogen auf das aktuelle Verzeichnis; geprüft wird nur, ob eine
    Datei vorhanden ist, nicht ihr Inhalt.
    """
    # Übergangsbestand bis ki-dev-ablauf-cak.7: config_cli liest den
    # Profilort aus der implement-Kopie im Gerüst. Erst hier laden,
    # damit `ki-dev -f` ein Paket von außen ohne diese Kopie fährt.
    from ki_dev.config_cli import config as show  # noqa: PLC0415

    show()


def main(argv: list[str] | None = None) -> None:
    args = sys.argv[1:] if argv is None else argv
    if args[:1] and args[0] in FILE_OPTIONS:
        run_flow(args[1:])
    else:
        app(args=args, prog_name="ki-dev")


def run_flow(args: list[str]) -> None:
    """``ki-dev -f NAME [BEFEHL] …``: ohne BEFEHL gilt der erste
    Befehl des Pakets (bei implement: start). ``step`` hat jeder
    Ablauf: ein Turn mit dem Executor manual."""
    if not args:
        _abort("-f braucht den Namen oder Pfad eines Ablaufs")
    name, rest = args[0], args[1:]
    try:
        path = find_flow(name, Path.cwd(), os.environ)
        flow = load_flow_file(path)
        if rest[:1] == [STEP]:
            step = typer.main.get_command(step_app(flow, path))
        else:
            command = typer.main.get_command(
                load_ops(flow, path, framework_commands)
            )
    except FlowError as exc:
        _abort(f"Ablauffehler: {exc}")
    errors.print(Text(f"Ablauf: {path}", style="dim"))
    if rest[:1] == [STEP]:
        step.main(args=rest[1:], prog_name=f"ki-dev -f {name} step")
        return
    names = list(getattr(command, "commands", {}))
    if rest and rest[0] not in names and rest[0] not in _HELP_WORDS:
        rest = [names[0], *rest]
    command.main(args=rest, prog_name=f"ki-dev -f {name}")


def _abort(message: str) -> NoReturn:
    errors.print(Text(message, style="red"))
    raise SystemExit(2)
