"""Herkunft von Mustereingaben und aufgelöste Zustandsnamen."""

from collections.abc import Mapping, Sequence
from typing import cast

NEXT = "@next"


class PatternError(ValueError):
    """Muster oder Phase verletzen die Namensregeln (Programmfehler)."""


def _check_next(
    phases: Sequence[Mapping[str, object]],
    states: Sequence[Mapping[str, object]],
    where: str,
) -> None:
    """Ein vorhandenes ``next`` nennt eine Phase oder einen Zustand auf
    oberster Ebene (Ablauf und eingebundener Katalog)."""
    known = {item["id"] for item in (*phases, *states)}
    for index, phase in enumerate(phases):
        if "next" in phase and phase["next"] not in known:
            raise PatternError(
                f"{where}: phase.{index} ({phase['id']}).next: "
                f"{phase['next']} ist weder Phase noch Zustand des "
                "Ablaufs"
            )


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
        if isinstance(declaration, dict):
            found[name] = {
                **declaration,
                "from": _origin(
                    phase, declaration["from"], locals_, globals_,
                    f"{label}.{name}", entry,
                ),
            }
        else:
            found[name] = _origin(
                phase, declaration, locals_, globals_,
                f"{label}.{name}", entry,
            )
    return found


def _origin(
    phase: Mapping[str, object],
    origin: str | list[str],
    locals_: list[str],
    globals_: list[str],
    label: str,
    entry: str,
) -> str | list[str]:
    """Ein Zustand oder eine Liste; jeder Name einzeln aufgelöst."""
    names = [origin] if isinstance(origin, str) else origin
    for name in names:
        if name not in locals_ and name not in globals_:
            raise PatternError(f"{label}: unbekannt {name}")
    resolved = [
        _target(phase, name, locals_, globals_, label, entry)
        for name in names
    ]
    return resolved[0] if isinstance(origin, str) else resolved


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


