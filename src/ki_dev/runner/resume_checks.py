"""Vorprüfung der resume-Optionen gegen den Halt, vor jeder Wirkung.

Abgleich und ``--abandon-interrupted`` nur im Halt ``uncertain``,
Antworten nur in Halten, die eine nehmen, und der Neuversuch ohne
Antwort nur nach belegtem Ausfall vor dem Turn (``pre_turn``).
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner.pre_turn import answer_required, failed_before_turn


def check_uncertain(
    status: str, abandon: bool, reconcile_result: Path | None,
    mixed: bool,
) -> None:
    """Halt ``uncertain`` setzt nur ein Abgleich oder, ausdrücklich,
    ``--abandon-interrupted`` fort; beide nehmen keine weiteren
    Optionen."""
    if abandon and reconcile_result is not None:
        raise ValueError(
            "--abandon-interrupted nicht mit --reconcile-result mischen"
        )
    option = "--abandon-interrupted" if abandon else "Abgleich"
    if (abandon or reconcile_result is not None) and (
        status != "uncertain"
    ):
        raise RunStoreError(
            f"Lauf wartet nicht auf einen Abgleich ({option})"
        )
    if (abandon or reconcile_result is not None) and mixed:
        raise ValueError(
            f"{option} nicht mit Antwort, Profil, Beads, --adapter "
            "oder Vorlaufoptionen mischen"
        )
    if (status == "uncertain" and not abandon
            and reconcile_result is None):
        raise RunStoreError(
            "Lauf wartet auf einen Abgleich: --reconcile-result DATEI; "
            "ohne Änderung seit Aufrufbeginn: --abandon-interrupted"
        )


def answer_retry(
    store: RunStore, record: Mapping, answer: str | None,
) -> bool:
    """Antwortoptionen prüfen; ``True``: Neuversuch ohne Antwort.
    Die Antwortpflicht im interaktiven Halt prüft ``resume`` unter
    der Schreibsperre."""
    status = record["status"]
    if (status != "paused_interactive"
            and answer is not None and not answer.strip()):
        raise ValueError("Antwort darf nicht leer sein")
    if answer is not None and status not in {
        "paused_interactive", "waiting", "awaiting_input", "stopped",
    }:
        raise ValueError(f"Antwort passt nicht zum Laufstatus {status}")
    # Neuversuch nach belegtem Ausfall vor dem Turn (udcd.2); jeder
    # andere interaktive Halt verlangt die Antwort in _prepare_answer.
    if answer is None and (status == "waiting" or failed_before_turn(
        store, status=status, pending=record.get("pending"),
        line=record["line"],
    )):
        if message := answer_required(store, record):
            raise ValueError(message)
        return True
    return False
