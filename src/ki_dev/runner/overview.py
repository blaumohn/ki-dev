"""Übersicht über die Läufe aller Repos, nur lesend.

Die Wurzel enthält je Repo einen Ordner und darin je Lauf einen Ordner
mit Datensatz. Die Uhr kommt als Parameter ``now``.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta
from pathlib import Path

from ki_dev.flow.binding import BindingError
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner.events import EVENTS_FILE
from ki_dev.runner.run_row import UnknownStatus, event_time, run_row
from ki_dev.runner.safety import SafetyStop

_DAY = timedelta(days=1)
_STALE_FIELDS = (
    "repo", "run_id", "flow", "bead_id", "status", "halted_since",
)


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
    stale_days: int,
) -> dict:
    """``runs`` im Zeitraum, offene Halte (``stale_halts``) ohne
    Zeitraum und Stand-Filter, ``unreadable`` und ``totals`` über
    ``runs``."""
    rows, unreadable = _read_runs(root, now, days)
    shown = _selected(rows, now, days, activity)
    return {
        "runs": shown,
        "stale_halts": _stale_halts(rows, now, stale_days),
        "unreadable": unreadable,
        "totals": _totals(shown),
    }


def _read_runs(
    root: Path, now: datetime, days: int,
) -> tuple[list[dict], list[dict]]:
    """Zeilen aller lesbaren Läufe und die unlesbaren im Zeitraum."""
    rows, unreadable = [], []
    for repo, store in _run_folders(root):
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


def _run_folders(root: Path) -> Iterator[tuple[str, RunStore]]:
    for repo in sorted(root.iterdir()):
        if not repo.is_dir():
            continue
        # Sperrdateien neben den Laufordnern haben keinen Datensatz
        # und fallen beim Lesen heraus.
        for entry in sorted(repo.iterdir()):
            yield repo.name, RunStore(repo, entry.name)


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
