"""Technische Freigabe ohne Antwort nach einem Ausfall vor dem Turn.

Gemeinsamer Nachweis für Haltwahl, ``resume``, Halt-Notiz und Status:
Ein Agentenausfall, dessen budgetierte Reservierung belegt keinen Turn
begann, hält in ``start_failed``; ``resume`` setzt ihn ohne
``--answer`` fort. Altläufe hielten dafür in ``paused_interactive``.
Nur lesend.
"""

from __future__ import annotations

from collections.abc import Mapping

from ki_dev.run_store import RunStore
from ki_dev.runner.call_proof import unstarted_blocker

_HALTS = {"start_failed", "paused_interactive"}


def failed_before_turn(
    store: RunStore, *, status: str,
    pending: Mapping[str, object] | None, line: int,
) -> bool:
    """Ob der Halt überhaupt ein Agentenausfall mit Reservierung ist;
    nur dann prüft ``retry_blocker`` die Belege."""
    if status not in _HALTS or not pending:
        return False
    if pending.get("call_id") is None:
        return False
    halts = [
        row for row in store.load_events()
        if row["region"] == "halt" and int(row["line"]) <= line
    ]
    return bool(halts) and halts[-1]["event"] == "agent_failed"


def retry_blocker(
    store: RunStore, *, status: str,
    pending: Mapping[str, object] | None, line: int,
) -> str | None:
    """``None``: Freigabe ohne Antwort belegt; sonst der Grund der
    ersten verletzten Bedingung."""
    if pending is None or not failed_before_turn(
        store, status=status, pending=pending, line=line,
    ):
        return "kein Halt nach Agentenausfall mit Reservierung"
    return turn_blocker(store, pending)


def turn_blocker(
    store: RunStore, pending: Mapping[str, object] | None,
) -> str | None:
    """``None``: Die offene Operation begann belegt keinen Turn
    (budgetierte Reservierung, Ledger, kein Artefakt); sonst der
    Grund. Prüft den Halt nicht, auch beim Senden von
    ``agent_failed`` verwendbar."""
    if pending is None or pending.get("call_id") is None:
        return "keine budgetierte Reservierung"
    operation = str(pending["id"])
    # Nicht über CallLedger: das Gerüst importiert sonst den
    # Adaptervertrag (tests/test_schichten.py).
    reason = unstarted_blocker(
        store, str(pending["call_id"]), operation,
    )
    if reason is not None:
        return reason
    if store.load_artifact(operation) is not None:
        return f"Artefakt der Operation {operation} liegt vor"
    return None


def answer_required(store: RunStore, record: Mapping) -> str | None:
    """Meldung, wenn ``resume`` ohne ``--answer`` den Halt nicht
    fortsetzen darf; ``None`` bei belegtem Ausfall vor dem Turn."""
    message = "Lauf wartet auf eine Antwort: --answer"
    facts = {
        "status": record["status"], "pending": record.get("pending"),
        "line": record["line"],
    }
    if not failed_before_turn(store, **facts):
        return message
    reason = retry_blocker(store, **facts)
    if reason is None:
        return None
    return f"{message}; kein belegter Ausfall vor dem Turn: {reason}"
