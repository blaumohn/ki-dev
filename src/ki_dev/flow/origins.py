"""Herkunft deklarierter Eingaben: ein Zustand oder eine Liste."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

Origin = str | tuple[str, ...] | dict
"""Zustandsname, Liste von Zustandsnamen oder
``{ from, optional }`` mit einem von beiden unter ``from``."""


def origin_names(origin: Origin) -> tuple[str, ...]:
    """Alle Zustandsnamen einer Herkunft (auch unter ``from``)."""
    if isinstance(origin, dict):
        origin = origin["from"]
    return (origin,) if isinstance(origin, str) else tuple(origin)


def origin_text(origin: Origin) -> str:
    """Herkunft für Diagnosen: ein Name oder alle mit „oder“."""
    return " oder ".join(origin_names(origin))


def inputs_of(item: Mapping) -> tuple[tuple[str, Origin], ...]:
    """``input`` einer Operation oder Kante mit Listen als Tupeln."""
    return tuple(
        (name, _frozen(origin))
        for name, origin in item.get("input", {}).items()
    )


def _frozen(origin: str | Sequence | dict) -> Origin:
    if isinstance(origin, dict):
        return {**origin, "from": _frozen(origin["from"])}
    return origin if isinstance(origin, str) else tuple(origin)
