"""Beads-Drift beim Einfrieren und nach dem Einfrieren.

Fremd ist ein geänderter Vorgang außerhalb der Lesemenge des Laufs.
Fremde Änderungen werden übernommen und genannt; Änderungen in der
Lesemenge brauchen ``resume RUN --accept-beads STAND``. Ohne
gespeicherte Lesemenge (ältere Laufdaten) bleibt der konservative Halt,
denn die Lesemenge lässt sich dort nicht nachweisen.
"""

from __future__ import annotations

from pathlib import Path

from ki_dev.deltas import (
    ChangeMedium,
    RefBoundary,
    VcsRef,
    build_beads_delta,
)
from ki_dev.ops.git.support import (
    BeadsDrift,
    FinalizationFailure,
    _text,
)


def check_beads_drift(
    source: Path, base: str, reviewed: str, current: str,
    scope: list[str] | None,
) -> list[str]:
    """Drift beim Einfrieren gegen die Laufbasis; liefert die
    hingenommenen fremden Vorgänge sortiert."""
    if base == reviewed == current:
        return []
    affected = scope is None
    ignored = set()
    if scope is not None:
        for result in sorted({reviewed, current} - {base}):
            changed = _changed(source, base, result)
            affected |= bool(changed.intersection(scope))
            ignored.update(changed.difference(scope))
    if affected:
        raise BeadsDrift(
            "Beads-/Dolt-Stand weicht von der Laufbasis ab; "
            "Fortsetzen mit: resume RUN "
            f"--accept-beads {current}"
        )
    return sorted(ignored)


def frozen_beads_drift(
    source: Path, frozen: dict[str, object], current: str,
) -> list[str]:
    """Drift nach dem Einfrieren gegen ``frozen.reviewed_beads_commit``;
    liefert die geänderten fremden Vorgänge sortiert. Ein geänderter
    Vorgang der Lesemenge oder eine fehlende Lesemenge ergibt einen
    fortsetzbaren Halt (``FinalizationFailure``)."""
    reviewed = _text(frozen, "reviewed_beads_commit")
    if current == reviewed:
        return []
    scope = _read_set(frozen)
    changed = sorted(_changed(source, reviewed, current))
    affected = (
        changed if scope is None
        else [item for item in changed if item in scope]
    )
    if scope is None or affected:
        raise FinalizationFailure(
            "Beads-/Dolt-Stand ist nach PASS gedriftet"
            + (" in: " + ", ".join(affected) if affected else "")
            + "; Fortsetzen mit: resume RUN "
            f"--accept-beads {current} --answer TEXT"
        )
    return changed


def _read_set(frozen: dict[str, object]) -> list[str] | None:
    scope = frozen.get("beads_read_set")
    if scope is None:
        return None
    if not isinstance(scope, list) or not all(
        isinstance(item, str) and item for item in scope
    ):
        raise FinalizationFailure(
            "Finalisierungsnachweis mit ungültigem beads_read_set"
        )
    return scope


def _changed(source: Path, base: str, result: str) -> set[str]:
    delta = build_beads_delta(source, RefBoundary(
        VcsRef(ChangeMedium.BEADS, base),
        VcsRef(ChangeMedium.BEADS, result),
    ))
    return {item.issue_id for item in delta.issues}
