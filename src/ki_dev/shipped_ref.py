"""Verweisform ``ki_dev:NAME`` auf eine von ki-dev ausgelieferte Datei.

Neutrales Modul ohne ki_dev-Importe: Musterkataloge
(``pattern_catalog``) und Leitlinienquellen (``shipped``) teilen die
Form, ohne einander zu kennen.
"""

from __future__ import annotations

SHIPPED_PREFIX = "ki_dev:"


def shipped_name(reference: str) -> str | None:
    """``NAME`` aus ``ki_dev:NAME``; ``None`` für jede andere Form."""
    if not reference.startswith(SHIPPED_PREFIX):
        return None
    return reference.removeprefix(SHIPPED_PREFIX)
