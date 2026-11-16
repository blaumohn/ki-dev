"""Herkunft von Mustereingaben und aufgelöste Zustandsnamen."""

from collections.abc import Mapping
from typing import cast

NEXT = "@next"


class PatternError(ValueError):
    """Muster oder Phase verletzen die Namensregeln (Programmfehler)."""


def _state_id(phase_id: str, local: str, entry: str) -> str:
    return phase_id if local == entry else f"{phase_id}.{local}"


def _with_origins(
    item: Mapping,
    phase: Mapping[str, object],
    locals_: list[str],
    globals_: list[str],
    label: str,
    entry: str,
) -> Mapping:
    """Musterzustand mit aufgelöster Herkunft seiner Eingaben."""
    if "operation" not in item:
        return item
    operations = [
        {
            **op,
            "input": _origins(
                phase,
                op["input"],
                locals_,
                globals_,
                f"{label}: {item['local']}.input",
                entry,
            ),
        }
        if "input" in op
        else op
        for op in item["operation"]
    ]
    return {**item, "operation": operations}


def _origins(
    phase: Mapping[str, object],
    inputs: object,
    locals_: list[str],
    globals_: list[str],
    label: str,
    entry: str,
) -> dict[str, object]:
    """Herkunft deklarierter Eingaben: lokaler oder globaler Zustand
    (kein ``@next``: eine Eingabe stammt von weiter vorn)."""
    found = {}
    for name, declaration in dict(cast(Mapping, inputs)).items():
        origin = (
            declaration["from"]
            if isinstance(declaration, dict) else declaration
        )
        if origin not in locals_ and origin not in globals_:
            raise PatternError(f"{label}.{name}: unbekannt {origin}")
        resolved = _target(
            phase, origin, locals_, globals_, label, entry
        )
        found[name] = (
            {**declaration, "from": resolved}
            if isinstance(declaration, dict) else resolved
        )
    return found


def _target(
    phase: Mapping[str, object],
    target: str,
    locals_: list[str],
    globals_: list[str],
    label: str,
    entry: str,
) -> str:
    if target == NEXT:
        if "next" not in phase:
            raise PatternError(f"{label}: {NEXT} ohne next")
        return str(phase["next"])
    if target in locals_:
        return _state_id(str(phase["id"]), target, entry)
    if target in globals_:
        return target
    raise PatternError(f"{label}: unbekanntes Ziel {target}")


