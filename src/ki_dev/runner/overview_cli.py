"""Kommandozeile ``ki-dev runs``: Argumente, Uhr und Ausgabe der
Übersicht (:mod:`ki_dev.runner.overview`)."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer

from ki_dev.runner.overview import run_overview
from ki_dev.runner.run_row import ACTIVITY
from ki_dev.runs_dirs import RUNS_DIRS, RunsDirsError, read_runs_dirs
from ki_dev.runtime_version import RuntimeVersionError, data_dir
from ki_dev.xdg_paths import runs_root

_ACTIVITIES = tuple(dict.fromkeys(ACTIVITY.values()))

_DAYS = Annotated[
    int,
    typer.Option(
        "--days", metavar="TAGE",
        help="Zeitraum: Läufe mit letztem Ereignis in diesen Tagen.",
    ),
]
_ACTIVITY = Annotated[
    str | None,
    typer.Option(
        "--activity", metavar="|".join(_ACTIVITIES),
        help="Nur Läufe mit diesem Stand.",
    ),
]
_STALE_DAYS = Annotated[
    int,
    typer.Option(
        "--stale-days", metavar="TAGE",
        help="Ab diesem Alter steht ein offener Halt in stale_halts.",
    ),
]
_ROOT = Annotated[
    Path | None,
    typer.Option(
        "--runs-root", metavar="PFAD",
        help="Wurzel der Laufdaten aller Repos "
        "(Vorgabe: XDG_STATE_HOME/ki-dev/runs).",
    ),
]


def runs(
    days: _DAYS = 7,
    activity: _ACTIVITY = None,
    stale_days: _STALE_DAYS = 2,
    root: _ROOT = None,
) -> None:
    """Läufe aller Repos als JSON ausgeben, nur lesend.

    runs: je Lauf repo, run_id, flow (Ablaufpaket), bead_id, status,
    activity (Stand), state, reason, halts (Anzahl Halte),
    halted_since, first und last (erstes und letztes Ereignis), calls,
    cost_usd und cost_complete (false bei Verbrauchslücken). Der
    Zeitraum (--days) richtet sich nach last; neueste zuerst. Auch die
    Laufordner aus DATA/runs-dirs werden gelesen; repo ist dort der
    Pfad des Ordners.

    stale_halts: Halte, die mindestens --stale-days offen sind, mit
    open_days; unabhängig von --days und --activity.

    unreadable: nicht lesbare Läufe mit repo, run_id und message. Der
    Zeitraum richtet sich nach der letzten lesbaren Zeile des
    Protokolls; ohne bestimmbaren Zeitpunkt erscheint der Lauf immer.

    totals: runs, calls, cost_usd und cost_complete über runs.

    Exit 0; 1 mit unlesbaren Läufen (Ausgabe vollständig); 2 bei
    fehlender Wurzel oder ungültigem Argument.
    """
    root = runs_root() if root is None else root
    if problem := _problem(root, days, activity, stale_days):
        typer.echo(problem, err=True)
        raise typer.Exit(2)
    folders, list_problems = _listed_folders(os.environ)
    document = run_overview(
        root, now=datetime.now(UTC), days=days, activity=activity,
        stale_days=stale_days, extra_folders=folders,
    )
    document["unreadable"].extend(list_problems)
    typer.echo(json.dumps(document, ensure_ascii=False, indent=2))
    if document["unreadable"]:
        raise typer.Exit(1)


def _listed_folders(
    environ: Mapping[str, str],
) -> tuple[list[Path], list[dict]]:
    """Laufordner aus DATA/runs-dirs (keine, wenn die Liste fehlt) und
    der Eintrag für ``unreadable``, falls sie nicht lesbar ist."""
    try:
        folders = read_runs_dirs(data_dir(environ))
    except (RunsDirsError, RuntimeVersionError) as exc:
        problem = {"repo": RUNS_DIRS, "run_id": "", "message": str(exc)}
        return [], [problem]
    return ([] if folders is None else folders), []


def _problem(
    root: Path, days: int, activity: str | None, stale_days: int,
) -> str | None:
    """Meldung zum ersten ungültigen Argument."""
    if days < 1:
        return "--days: mindestens 1 Tag angeben"
    if stale_days < 1:
        return "--stale-days: mindestens 1 Tag angeben"
    if activity is not None and activity not in _ACTIVITIES:
        return f"--activity: erlaubt sind {', '.join(_ACTIVITIES)}"
    if not root.is_dir():
        return f"Wurzel der Laufdaten fehlt: {root}"
    return None
