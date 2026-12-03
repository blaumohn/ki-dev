"""Daten und Bearbeiterschnittstelle einer Übergabe."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from ki_dev.flow.model import Transition
from ki_dev.runner.events import MACHINE


@dataclass(frozen=True)
class Handoff:
    """Eine Übergabe des Laufs: Zustand, Kennung des Versuchs (bindet
    die Antwort), die Laufdaten und der Weg dieses Aufrufs bis zu ihr
    (eine Kante kann die Übergabe bestimmen)."""

    state: str
    attempt: str
    data: Mapping[str, object]
    path: tuple[Transition, ...] = ()
    operation: str | None = None
    """Kennung der offenen Operation (Präfix der Budget-Kennung)."""
    call_id: str | None = None
    """Budgetreservierung vor ``start`` (``None``: nicht gebucht)."""
    guards: frozenset[str] = frozenset()
    """Wächter, die bei der Übergabe am Laufmodell gelten."""
    renewals: Mapping[str, str] = field(default_factory=dict)
    """Rolle → Schlüssel der Sitzung, die nach einer Pause an der
    Kontextgrenze gilt."""
    renewed: bool = False
    """Die Sitzung ist neu und hat noch nicht geantwortet."""


TurnRun = Callable[[Handoff], Mapping[str, object]]
"""Bearbeitet eine Übergabe und liefert ``{"event": …, "update": …}``:
das Ereignis der Antwort und die neuen Laufdaten, dazu wahlweise
``"adapter"``: wer antwortete (Name des Executors, im Protokoll)."""


def answered_by(answer: object) -> str:
    """Wer eine Übergabe beantwortete (geprüfte Antwort): der
    Executor, sonst ki-dev selbst."""
    by = answer.get("adapter") if isinstance(answer, Mapping) else None
    return by if isinstance(by, str) else MACHINE


_ANSWER = {
    "type": "object",
    "required": ["event", "update"],
    "additionalProperties": False,
    "properties": {
        "event": {"type": "string", "minLength": 1},
        "update": {"type": "object"},
        "adapter": {"type": "string", "minLength": 1},
        # Verbrauchsnachweis des Abgleichs (nur ``reconcile`` einer
        # budgetierten Reservierung); ohne ihn bleibt Antwort gültig.
        "usage": {"type": "object"},
    },
}
