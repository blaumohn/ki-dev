"""Modell und Stärke je Modellantwort aus Claude-Transkriptzeilen.

Eine Modellantwort ist eine eindeutige ``message.id`` unter den echten
assistant-Zeilen des Hauptdialogs; Claude schreibt je Inhaltsblock
eine eigene Zeile mit derselben ``message.id``. Gemeldet werden
``message.model`` (das antwortende Modell, nicht ``requestedModel``)
und ``effort``. Zeilen mit ``isSidechain`` oder ``isMeta`` stammen
nicht aus dem Hauptdialog, synthetische Zeilen von keinem Modell;
beide zählen nicht. Fehlende Angaben brechen das Lesen nie ab: ohne
``effort`` steht ``None`` im Paar, ohne ``message.model`` oder
``message.id`` zählt die Zeile nicht und erscheint nur in der
Diagnose ``model_metadata_missing``.
"""

from __future__ import annotations

from collections import Counter

from .claude_transcript_schema import line_error
from .session_transcript import ModelUse, model_use_key

SYNTHETIC_MODEL = "<synthetic>"
MISSING_KEY = "model_metadata_missing"


class ModelUsage:
    """Sammelt je ``message.id`` das Paar aus Modell und Stärke."""

    def __init__(self) -> None:
        self._pairs: dict[str, tuple[str, str | None]] = {}

    def add(
        self, entry: dict, number: int, stats: Counter[str]
    ) -> None:
        """Eine geprüfte assistant-Zeile berücksichtigen."""
        if not _counts(entry):
            return
        message = entry["message"]
        if "model" not in message or "id" not in message:
            stats[MISSING_KEY] += 1
            return
        pair = (message["model"], entry.get("effort"))
        known = self._pairs.setdefault(message["id"], pair)
        self._pairs[message["id"]] = _merged(known, pair, number)

    def result(self) -> tuple[ModelUse, ...]:
        """Paare nach Modell und Stärke sortiert, mit Antwortzahl."""
        counts = Counter(self._pairs.values())
        return tuple(
            sorted(
                (
                    ModelUse(model=model, effort=effort, responses=n)
                    for (model, effort), n in counts.items()
                ),
                key=model_use_key,
            )
        )


def _counts(entry: dict) -> bool:
    return (
        not entry["isSidechain"]
        and not entry.get("isMeta", False)
        and entry["message"].get("model") != SYNTHETIC_MODEL
    )


def _merged(
    known: tuple[str, str | None],
    pair: tuple[str, str | None],
    number: int,
) -> tuple[str, str | None]:
    """Weitere Zeile derselben Antwort; fehlende Stärke übernimmt die
    vorhandene, ein abweichender Wert ist ein Fehler."""
    efforts = {known[1], pair[1]} - {None}
    if known[0] != pair[0] or len(efforts) > 1:
        raise line_error(
            number,
            "message.id mit abweichendem Modell oder abweichender "
            "Stärke",
        )
    return known[0], next(iter(efforts), None)
