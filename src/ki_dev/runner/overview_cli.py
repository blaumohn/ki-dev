"""Kommandozeile ``ki-dev runs``: Argumente, Uhr und Ausgabe der
Übersicht (:mod:`ki_dev.runner.overview`)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer

from ki_dev.run_paths import runs_root
from ki_dev.runner.overview import run_overview
from ki_dev.runner.run_row import ACTIVITY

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
    Zeitraum (--days) richtet sich nach last; neueste zuerst.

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
    document = run_overview(
        root, now=datetime.now(UTC), days=days, activity=activity,
        stale_days=stale_days,
    )
    typer.echo(json.dumps(document, ensure_ascii=False, indent=2))
    if document["unreadable"]:
        raise typer.Exit(1)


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
