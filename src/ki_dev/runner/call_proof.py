"""Nachweis aus dem Ledger, dass ein Aufruf keinen Turn begann.

Belegt ist er nur durch eine budgetierte Reservierung derselben
Operation, einen Abschluss mit ausdrücklichem ``started: false`` ohne
Verbrauch und keinen Verbrauchsbeleg. Jeder andere Stand ist ein
benannter Grund; nichts wird ersatzweise angenommen.
"""

from __future__ import annotations

from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner.call_records import (
    RecordViolation,
    load_result,
    load_start,
)

_KIND = {"start": "Startdatei", "result": "Ergebnisdatei"}
_LOADERS = {"start": load_start, "result": load_result}


def unstarted_blocker(
    store: RunStore, call_id: str, operation: str,
) -> str | None:
    """``None``, wenn belegt ist, dass kein Turn begann; sonst ein
    bereinigter Grund mit Datei und Feldpfad, ohne Rohwerte. Nur
    lesend; ``OSError`` beim Lesen eines vorhandenen Nachweises geht
    an den Aufrufer."""
    documents = {}
    for suffix, load in _LOADERS.items():
        try:
            document = load(store, call_id)
        except RecordViolation as exc:
            problem = f"Feld {exc.field} ungültig"
            return f"{_label(call_id, suffix)}: {problem}"
        except RunStoreError as exc:
            return f"{_label(call_id, suffix)}{_read_problem(exc)}"
        field = _unproven_field(suffix, document)
        if field is not None:
            return f"{_label(call_id, suffix)}: Feld {field} ungültig"
        documents[suffix] = document
    if documents["start"]["operation"] != operation:
        return f"{_label(call_id, 'start')}: fremde Operation"
    if store.usage_files(call_id):
        return f"Verbrauchsbeleg usage/{call_id} vorhanden"
    return None


def _label(call_id: str, suffix: str) -> str:
    """Nachweis im Grund: Art und Datei relativ zum Laufordner."""
    return f"{_KIND[suffix]} calls/{call_id}-{suffix}.json"


def _read_problem(error: RunStoreError) -> str:
    """Roh gelesen: Die Datei fehlt, ist falsch kodiert oder kein
    JSON."""
    if isinstance(error.__cause__, FileNotFoundError):
        return " fehlt"
    if isinstance(error.__cause__, UnicodeDecodeError):
        return ": ungültige Kodierung"
    return ": kein gültiges JSON"


def _unproven_field(suffix: str, document: dict) -> str | None:
    """Feld des Nachweises, das die Beweisbedingung verletzt:
    budgetierte Reservierung mit Operation, Abschluss ohne Turn und
    ohne Verbrauch."""
    if suffix == "start":
        if document["metered"] is not True:
            return "metered"
        operation = document.get("operation")
        if not isinstance(operation, str) or not operation.strip():
            return "operation"
        return None
    if document.get("started") is not False:
        return "started"
    if "usage" not in document or document["usage"] is not None:
        return "usage"
    return None
