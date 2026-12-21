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

from ki_dev.flow.consequence import (
    reviews_without_consequence,
    warning_text,
)
from ki_dev.flow.model import FlowError, load_flow_file
from ki_dev.flow.package import find_flow
from ki_dev.flow_cli import app as flow_app
from ki_dev.flow_ops import load_ops
from ki_dev.runner.cli import commands as framework_commands
from ki_dev.runner.overview_cli import runs as runs_command
from ki_dev.runtime_handover import (
    RuntimeHandoverError,
    hand_over,
    resume_reference,
)
from ki_dev.session_cli import app as session_app
from ki_dev.workdir_cli import app as workdir_app

FILE_OPTIONS = ("-f", "--file")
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
        "Beispiel: ki-dev -f implement start BEAD --profile p.toml."
    ),
    no_args_is_help=True,
    add_completion=False,
)
app.add_typer(flow_app, name="flow")
app.add_typer(session_app, name="session")
app.add_typer(workdir_app, name="workdir")
app.command("runs")(runs_command)


@app.command("config")
def config() -> None:
    """Konfigurationsorte der ki-dev-Befehle auflisten.

    Bezogen auf das aktuelle Verzeichnis; geprüft wird nur, ob eine
    Datei vorhanden ist, nicht ihr Inhalt.
    """
    from ki_dev.config_cli import config as show  # noqa: PLC0415

    show()


@app.command("build-status")
def build_status(
    wait: bool = typer.Option(
        False, "--wait", help="Warten, bis kein Bau mehr läuft."
    ),
) -> None:
    """Ob gerade eine Runtime oder ein Agent-Image gebaut wird.

    Exit 0 ohne Bau, 3 bei laufendem Bau, 2 bei ungültigem DATA.
    """
    from ki_dev.build_lock import (  # noqa: PLC0415
        BUSY,
        build_running,
        busy_message,
    )
    from ki_dev.runtime_version import (  # noqa: PLC0415
        RuntimeVersionError,
        data_dir,
    )

    try:
        data = data_dir(os.environ)
    except RuntimeVersionError as exc:
        _abort(f"build-status: {exc}")
    info = build_running(data, wait)
    if info is None:
        print("kein Bau")
        return
    print(busy_message(info))
    raise typer.Exit(BUSY)


def main(argv: list[str] | None = None) -> None:
    args = sys.argv[1:] if argv is None else argv
    if args[:1] and args[0] in FILE_OPTIONS:
        run_flow(args[1:])
    else:
        app(args=args, prog_name="ki-dev")


def run_flow(args: list[str]) -> None:
    """``ki-dev -f NAME [BEFEHL] …``: ohne BEFEHL gilt der erste
    Befehl des Pakets (bei implement: start)."""
    if not args:
        _abort("-f braucht den Namen oder Pfad eines Ablaufs")
    name, rest = args[0], args[1:]
    _resume_in_run_version(args, rest)
    try:
        path = find_flow(name, Path.cwd(), os.environ)
        flow = load_flow_file(path)
        command = typer.main.get_command(
            load_ops(flow, path, framework_commands)
        )
    except FlowError as exc:
        _abort(f"Ablauffehler: {exc}")
    errors.print(Text(f"Ablauf: {path}", style="dim"))
    for finding in reviews_without_consequence(flow):
        errors.print(Text(warning_text(finding), style="yellow"))
    names = list(getattr(command, "commands", {}))
    if rest and rest[0] not in names and rest[0] not in _HELP_WORDS:
        rest = [names[0], *rest]
    # obj: Ablauf wie aufgerufen; answer übergibt ihn unverändert.
    command.main(args=rest, prog_name=f"ki-dev -f {name}", obj=name)


def _resume_in_run_version(args: list[str], rest: list[str]) -> None:
    """Bei ``resume RUN`` vor dem Laden des Ablaufs an die
    Runtime-Version des Laufs übergeben; kehrt zurück, wenn der Lauf
    hier fortsetzt."""
    reference = resume_reference(rest)
    if reference is None:
        return
    try:
        hand_over(args, reference, os.environ, sys.prefix)
    except RuntimeHandoverError as exc:
        _abort(str(exc))


def _abort(message: str) -> NoReturn:
    errors.print(Text(message, style="red"))
    raise SystemExit(2)
