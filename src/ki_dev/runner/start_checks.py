"""Prüfungen der Voraussetzungen beim Start eines Laufs."""

from collections.abc import Callable
from pathlib import Path
from typing import Literal, NamedTuple

from ki_dev.flow.model import Flow
from ki_dev.run_store import TURN_HANDOFFS

CheckSource = Literal["profile", "pyproject"]
"""Herkunft der wirksamen Prüfeinträge: ``[[tests]]`` des Profils
oder die Projekttabelle in pyproject.toml."""


class FirstHandoffChecks[T](NamedTuple):
    """Startprüfung der ersten Übergabe: Prüfbefehle für die Kriterien
    (``None``: nicht prüfen), fehlende ``[recheck]``-Tabelle und
    Herkunft der Prüfeinträge für den Ausweg."""

    criteria_checks: tuple[T, ...] | None
    missing_recheck: bool
    source: CheckSource


def first_handoff_checks[T](
    flow: Flow, run_dir: Path, commands: Callable[[], tuple[T, ...]],
    *, profile_checks: bool, recheck: object,
    operations: tuple[str, str],
    errors: tuple[type[ValueError], type[ValueError]],
) -> FirstHandoffChecks[T]:
    """Prüfungen der ersten Übergabe, solange der Lauf keine
    geschrieben hat; danach galt die Prüfung als bestanden. Auch die
    Fortsetzung eines an ihr gescheiterten Starts holt sie nach.
    ``operations`` sind Vorlauf und Nachprüfung, ``errors`` fehlende
    und ungültige Projekttabelle (:func:`criteria_checks`)."""
    source: CheckSource = "profile" if profile_checks else "pyproject"
    if turn_handoff_written(run_dir):
        return FirstHandoffChecks(None, False, source)
    preflight, recheck_operation = operations
    missing, invalid = errors
    return FirstHandoffChecks(
        criteria_checks(
            flow, commands, operation=preflight, missing=missing,
            invalid=invalid,
        ),
        missing_recheck(flow, recheck, recheck_operation),
        source,
    )


def turn_handoff_written(run_dir: Path) -> bool:
    """Wahr, sobald der Lauf eine Übergabe abgelegt hat; der Ausführer
    schreibt sie erst nach erfolgreichem Rendern."""
    directory = run_dir / TURN_HANDOFFS
    return directory.is_dir() and any(directory.glob("*.md"))


def missing_recheck(
    flow: Flow, recheck: object, operation: str,
) -> bool:
    return recheck is None and any(
        binding.do == operation for binding in flow.bindings.values()
    )


def criteria_checks[T](
    flow: Flow, commands: Callable[[], tuple[T, ...]], *,
    operation: str, missing: type[ValueError],
    invalid: type[ValueError],
) -> tuple[T, ...] | None:
    """Wirksame Prüfbefehle für die Startprüfung der Kriterien;
    ``None`` bei Abläufen ohne Vorlauf. Fehlt die Projekttabelle, hat
    kein Befehl einen Eintrag. Ungültige Konfiguration meldet der
    Vorlauf wie bisher."""
    if not any(b.do == operation for b in flow.bindings.values()):
        return None
    try:
        return commands()
    except missing:
        return ()
    except invalid:
        return None
