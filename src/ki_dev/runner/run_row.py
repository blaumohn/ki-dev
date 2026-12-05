"""Zeile eines Laufs für Übersichten, nur lesend.

Status, Zustand, Grund und Verbrauch stammen allein aus
:func:`~ki_dev.runner.history.status_document`; die Zeile ergänzt, was
Manifest, Datensatz und Ereignisprotokoll darüber hinaus belegen.
"""

from __future__ import annotations

from datetime import datetime

from ki_dev.flow.binding import validate
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner.events import EVENT_SCHEMA
from ki_dev.runner.history import status_document

ACTIVITY = {
    "running": "running",
    "quota_waiting": "running",
    # Ab hier fährt kein Prozess den Lauf.
    "awaiting_input": "halted",
    "stopped": "halted",
    "context_paused": "halted",
    "uncertain": "halted",
    "start_failed": "halted",
    "paused_interactive": "halted",
    "waiting": "halted",
    "aborted": "halted",
    "finished": "finished",
}
"""Stand (``activity``) je Status eines Laufs."""

_TEXT = {"type": "string", "pattern": r"\S"}
ROW_INPUT = {
    "manifest": {
        "type": "object",
        "required": ["package"],
        "properties": {"package": _TEXT},
    },
    "record": {
        "type": "object",
        "required": ["data"],
        "properties": {
            "data": {
                "type": "object",
                "required": ["bead_id"],
                "properties": {"bead_id": _TEXT},
            },
        },
    },
}
"""Verträge der hier gelesenen Felder aus Manifest und Datensatz."""

_EVENT_FIELDS = ("region", "state", "target")
_EVENT_INPUT = {
    "type": "object",
    "required": list(_EVENT_FIELDS),
    "properties": {
        name: EVENT_SCHEMA["properties"][name] for name in _EVENT_FIELDS
    },
}
"""Nur die hier gelesenen Felder: Zeilen von Altläufen müssen nicht
das ganze Protokollschema erfüllen."""


class UnknownStatus(ValueError):
    """Status ohne Eintrag in :data:`ACTIVITY`."""


def activity(status: str) -> str:
    if status not in ACTIVITY:
        raise UnknownStatus(status)
    return ACTIVITY[status]


def run_row(store: RunStore) -> dict:
    manifest = store.load_manifest()
    record = store.load_record()
    _check_input({"manifest": manifest, "record": record})
    document = status_document(store)
    events = _checked_events(store)
    status = document["status"]
    stand = activity(status)
    halts = [row["ts"] for row in events if _is_halt(row)]
    usage = document["usage"]
    return {
        "run_id": store.run_id,
        "flow": manifest["package"],
        "bead_id": record["data"]["bead_id"],
        "status": status,
        "activity": stand,
        "state": document["state"],
        "reason": document["reason"],
        "halts": len(halts),
        "halted_since": _halted_since(store, status, events, halts),
        "first": events[0]["ts"],
        "last": events[-1]["ts"],
        "calls": usage["calls"],
        "cost_usd": usage["cost_usd"],
        "cost_complete": not usage["gaps"],
    }


def event_time(row: object) -> datetime | None:
    """``ts`` einer Protokollzeile; ``None``, wenn er fehlt, unlesbar
    ist oder keine Zeitzone nennt."""
    value = row.get("ts") if isinstance(row, dict) else None
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return None if moment.utcoffset() is None else moment


def _check_input(values: dict) -> None:
    for name, schema in ROW_INPUT.items():
        validate(values[name], schema, name, property_paths=True)


def _checked_events(store: RunStore) -> list[dict]:
    events = store.load_events()
    if not events:
        raise RunStoreError(f"Lauf {store.run_id}: kein Ereignis")
    for number, row in enumerate(events, start=1):
        where = f"events.jsonl Zeile {number}"
        validate(row, _EVENT_INPUT, where, property_paths=True)
        if event_time(row) is None:
            raise RunStoreError(
                f"{where}: Feld ts unlesbar oder ohne Zeitzone"
            )
    return events


def _is_halt(row: dict) -> bool:
    """Kante der Region ``halt``, mit der ein fahrender Lauf anhält."""
    return (
        row["region"] == "halt"
        and row["state"] == "running"
        and activity(row["target"]) == "halted"
    )


def _halted_since(
    store: RunStore, status: str, events: list[dict], halts: list[str],
) -> str | None:
    if status == "aborted":
        # Ohne Halt beendet: offen seit dem letzten Lebenszeichen.
        return events[-1]["ts"]
    if activity(status) != "halted":
        return None
    if not halts:
        raise RunStoreError(
            f"Lauf {store.run_id}: Status {status} ohne Halt-Ereignis "
            "in events.jsonl"
        )
    return halts[-1]
