"""Prüfungen der Voraussetzungen beim Start eines Laufs."""

from collections.abc import Callable

from ki_dev.flow.model import Flow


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
