"""Profilschlüssel einer Grenze im Haltgrund.

Wer eine Grenze liest, liest sie über :func:`profile_limit` und erhält
mit dem Wert den Zusatz, der ihren Schlüssel nennt; eine zweite Liste
der Schlüssel gibt es nicht.
"""

from __future__ import annotations

from collections.abc import Mapping

RUN = "limits.run"
"""Profilpfad der laufweiten Grenzen."""
PROFILE_KEY = " (Profil: "
"""Anfang des Profilschlüssels am Ende eines Haltgrunds."""


def names_profile_limit(reason: str | None) -> bool:
    """Der Haltgrund nennt mindestens eine Profilgrenze."""
    return reason is not None and PROFILE_KEY in reason


def profile_limit(
    part: Mapping, where: str, name: str
) -> tuple[object, str]:
    """Grenze ``name`` aus ``part`` (Profilpfad ``where``) und der
    Zusatz, der sie im Haltgrund nennt."""
    value = part[name]
    shown = f"{value:g}" if isinstance(value, float) else value
    return value, f"{PROFILE_KEY}{where}.{name} = {shown})"
