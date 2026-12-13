"""Alle Deltas der Reihe nach prüfen und anwenden (rein).

Die Deltas folgen der Position ihrer Nachricht, bei Gleichstand dem
Dateinamen; so hängt der Stand nicht von der Dateifolge ab. Jedes
Delta wird gegen den Stand davor geprüft. Das erste abgelehnte beendet
den Aufbau mit einer Meldung aus Dateiname und Befunden.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from .contract import ContractError
from .delta_check import check_delta
from .state import EMPTY, apply_delta
from .state_contract import Finding


def apply_deltas(
    deltas: Sequence[tuple[str, object]],
    abschnitte: Sequence[Mapping],
    nachrichten: Sequence[Mapping],
) -> dict:
    """Stand aus ``(Dateiname, Delta)``-Paaren."""
    positions = {m["kennung"]: m["position"] for m in nachrichten}
    stand: dict = EMPTY
    seen: set[str] = set()
    for name, delta in sorted(
        deltas, key=lambda d: _order(d, positions)
    ):
        findings = check_delta(stand, abschnitte, nachrichten, delta)
        if not findings:
            findings = _duplicate_findings(delta, seen)
        if findings:
            raise ContractError(
                f"{name}: " + "; ".join(f.describe() for f in findings)
            )
        seen.add(delta["nachricht"])
        stand = apply_delta(stand, delta, positions)
    return stand


def _duplicate_findings(
    delta: Mapping, seen: set[str]
) -> list[Finding]:
    """Höchstens ein Delta je Nachricht; das braucht alle Deltas und
    steht deshalb hier statt in ``check_delta``."""
    if delta["nachricht"] not in seen:
        return []
    return [
        Finding(
            None,
            "nachricht",
            delta["nachricht"],
            ": zweites Delta zur Nachricht",
        )
    ]


def _order(item: tuple[str, object], positions: Mapping[str, int]):
    name, delta = item
    message = (
        delta.get("nachricht") if isinstance(delta, dict) else None
    )
    position = (
        positions.get(message, -1) if isinstance(message, str) else -1
    )
    return position, name
