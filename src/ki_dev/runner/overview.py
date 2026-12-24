"""Übersicht über die Läufe aller Repos, nur lesend.

Die Wurzel enthält je Repo einen Ordner und darin je Lauf einen Ordner
mit Datensatz; weitere Laufordner (RUN direkt) kommen als
``extra_folders``. Die Uhr kommt als Parameter ``now``.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from pathlib import Path

from ki_dev.flow.binding import BindingError
from ki_dev.run_folders import folder_stores, run_stores
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner.events import EVENTS_FILE
from ki_dev.runner.run_row import UnknownStatus, event_time, run_row
from ki_dev.runner.safety import SafetyStop

_DAY = timedelta(days=1)
_STALE_FIELDS = (
    "repo", "run_id", "flow", "bead_id", "status", "halted_since",
)
_MISSING_FOLDER = "Laufordner aus runs-dirs fehlt"
_UNREADABLE_FOLDER = "Laufordner aus runs-dirs nicht lesbar"


def _own_text(error: Exception, _run_dir: Path) -> str:
    return str(error)


def _usage_text(_error: Exception, _run_dir: Path) -> str:
    # Der Ausnahmetext nennt Sitzungs-ID und Beträge.
    return "Verbrauchsnachweis widersprüchlich"


def _json_text(_error: Exception, _run_dir: Path) -> str:
    # Roh scheitert nur das Protokoll; andere Nachweise meldet
    # RunStore als RunStoreError.
    return f"ungültiges JSON: {EVENTS_FILE}"


def _encoding_text(_error: Exception, _run_dir: Path) -> str:
    # Wie bei JSON: roh liest nur das Protokoll.
    return f"ungültige Kodierung: {EVENTS_FILE}"


def _file_text(error: OSError, run_dir: Path) -> str:
    if error.filename is None:
        return "Laufdaten nicht lesbar"
    return f"nicht lesbar: {os.path.relpath(error.filename, run_dir)}"


def _status_text(error: Exception, _run_dir: Path) -> str:
    return f"unbekannter Status: {error}"


_MESSAGES: tuple[tuple[type[Exception], Callable], ...] = (
    (BindingError, _own_text),
    (RunStoreError, _own_text),
    (SafetyStop, _usage_text),
    (json.JSONDecodeError, _json_text),
    (UnicodeDecodeError, _encoding_text),
    (OSError, _file_text),
    (UnknownStatus, _status_text),
)
"""Erwartete Lesefehler eines Laufs und ihre bereinigte Meldung,
spezifischste Klasse zuerst."""

_UNREADABLE = tuple(kind for kind, _ in _MESSAGES)


def run_overview(
    root: Path, *, now: datetime, days: int, activity: str | None,
    stale_days: int, extra_folders: Sequence[Path] = (),
) -> dict:
    """``runs`` im Zeitraum, offene Halte (``stale_halts``) ohne
    Zeitraum und Stand-Filter, ``unreadable`` und ``totals`` über
    ``runs``. Läufe aus ``extra_folders`` tragen als ``repo`` den Pfad
    ihres Ordners; ein Lauf erscheint nur einmal."""
    stores, unusable = _all_stores(root, extra_folders)
    rows, unreadable = _read_runs(stores, now, days)
    shown = _selected(rows, now, days, activity)
    return {
        "runs": shown,
        "stale_halts": _stale_halts(rows, now, stale_days),
        "unreadable": [*unreadable, *unusable],
        "totals": _totals(shown),
    }


def _all_stores(
    root: Path, extra_folders: Sequence[Path],
) -> tuple[list[tuple[str, RunStore]], list[dict]]:
    """Ablagen unter ``root``, danach die der weiteren Laufordner ohne
    schon gelesene Läufe; dazu die fehlenden und nicht lesbaren
    Ordner als unlesbar."""
    stores = list(run_stores(root))
    seen = {store.run_dir.resolve() for _, store in stores}
    unusable = []
    for folder in extra_folders:
        listed, problem = _listed_stores(folder)
        if problem is not None:
            unusable.append({
                "repo": str(folder), "run_id": "", "message": problem,
            })
        for store in listed:
            if (run_dir := store.run_dir.resolve()) not in seen:
                seen.add(run_dir)
                stores.append((str(folder), store))
    return stores, unusable


def _listed_stores(folder: Path) -> tuple[list[RunStore], str | None]:
    """Ablagen eines Ordners aus der Liste; fehlt er, ist er kein
    Ordner oder lässt er sich nicht lesen, keine Ablagen und die
    Meldung dazu."""
    if not folder.is_dir():
        return [], _MISSING_FOLDER
    try:
        return list(folder_stores(folder)), None
    except OSError:
        return [], _UNREADABLE_FOLDER


def _read_runs(
    stores: list[tuple[str, RunStore]], now: datetime, days: int,
) -> tuple[list[dict], list[dict]]:
    """Zeilen aller lesbaren Läufe und die unlesbaren im Zeitraum."""
    rows, unreadable = [], []
    for repo, store in stores:
        try:
            if not store.record_path.is_file():
                continue
            rows.append({"repo": repo, **run_row(store)})
        except _UNREADABLE as exc:
            last = _last_readable_time(store)
            if last is None or _age_days(last, now) <= days:
                unreadable.append({
                    "repo": repo,
                    "run_id": store.run_id,
                    "message": _message(exc, store.run_dir),
                })
    return rows, unreadable


def _message(error: Exception, run_dir: Path) -> str:
    describe = next(
        text for kind, text in _MESSAGES if isinstance(error, kind)
    )
    return describe(error, run_dir)


def _last_readable_time(store: RunStore) -> datetime | None:
    """``ts`` der letzten Protokollzeile, aus der er sich lesen lässt;
    ``None``, wenn er sich nicht bestimmen lässt."""
    try:
        lines = (store.run_dir / EVENTS_FILE).read_bytes().splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        try:
            row = json.loads(line)
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
        if (moment := event_time(row)) is not None:
            return moment
    return None


def _age_days(moment: datetime, now: datetime) -> float:
    # Als Zahl verglichen, läuft auch ein sehr langer Zeitraum nicht
    # über den Datumsbereich hinaus.
    return (now - moment) / _DAY


def _selected(
    rows: list[dict], now: datetime, days: int, activity: str | None,
) -> list[dict]:
    recent = [
        row for row in rows
        if _age_days(datetime.fromisoformat(row["last"]), now) <= days
        and activity in (None, row["activity"])
    ]
    return sorted(
        recent,
        key=lambda row: datetime.fromisoformat(row["last"]),
        reverse=True,
    )


def _stale_halts(
    rows: list[dict], now: datetime, stale_days: int,
) -> list[dict]:
    """Seit mindestens ``stale_days`` offene Halte, ältester zuerst."""
    halted = sorted(
        (
            (datetime.fromisoformat(row["halted_since"]), row)
            for row in rows if row["activity"] == "halted"
        ),
        key=lambda item: item[0],
    )
    return [
        {
            **{name: row[name] for name in _STALE_FIELDS},
            "open_days": (now - since).days,
        }
        for since, row in halted
        if _age_days(since, now) >= stale_days
    ]


def _totals(rows: list[dict]) -> dict:
    return {
        "runs": len(rows),
        "calls": sum(row["calls"] for row in rows),
        "cost_usd": sum(row["cost_usd"] for row in rows),
        "cost_complete": all(row["cost_complete"] for row in rows),
    }
