"""Funktionen eines Paket-Moduls als Katalogoperationen.

Standard-Paketvertrag (:func:`ki_dev.handoff.package.load_package_ops`):
``[op.NAME] do = "FUNKTION"`` ohne Punkt nennt eine Funktion des
``ops``-Moduls; ein ``do`` mit Punkt nennt eine Katalogoperation des
Musterkatalogs. Die Funktion erhält einen :class:`Context` und gibt
den Namen eines Ereignisses zurück oder ein Objekt mit ``event`` und
weiteren Laufdaten.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

from ki_dev.flow.binding import OperationSpec
from ki_dev.flow.model import Flow, FlowError

EVENT = "event"


@dataclass(frozen=True)
class Context:
    """Was eine Paketfunktion erhält: Arbeitsordner des Laufs und die
    Eingaben ihrer Bindung (``input`` von ``[op.NAME]``) nach Namen."""

    workdir: Path
    inputs: Mapping[str, object]


@dataclass(frozen=True)
class PackageFunction:
    function: Callable[[Context], object]
    inputs: tuple[str, ...]

    def spec(self, workdir: Path) -> OperationSpec:
        """Katalogeintrag mit dem einmal erfassten Arbeitsordner."""
        def execute(*args: object) -> object:
            inputs = dict(zip(self.inputs, args, strict=True))
            result = self.function(Context(workdir, inputs))
            return _event_object(result)

        return OperationSpec(
            execute,
            {"type": "array"},
            {"type": "object"},
        )


def package_functions(
    flow: Flow, module: ModuleType, *, pattern: bool
) -> dict[str, PackageFunction]:
    """Funktionen, die die Bindungen des Ablaufs nennen; eine fehlende
    ist ein Ladefehler mit Paketpfad und Name. Ohne Musterkatalog
    (``pattern``) muss jede Bindung eine Funktion nennen."""
    found: dict[str, PackageFunction] = {}
    for name, binding in flow.bindings.items():
        if "." in binding.do and pattern:
            continue
        function = getattr(module, binding.do, None)
        if "." in binding.do or not callable(function):
            raise FlowError(
                f"{_label(flow, module)}: op.{name}.do {binding.do} "
                "ist keine Funktion des Moduls"
            )
        known = found.setdefault(
            binding.do, PackageFunction(function, binding.input)
        )
        if known.inputs != binding.input:
            raise FlowError(
                f"{_label(flow, module)}: op.{name}.input weicht von "
                f"einer anderen Bindung von {binding.do} ab"
            )
    return found


def _label(flow: Flow, module: ModuleType) -> str:
    """Ablauf und Ort des Moduls: ``./PAKET`` allein sagt nicht,
    welches Paket gemeint ist, wenn mehrere Orte es anbieten."""
    return (
        f"{flow.name}.toml: ops-Modul {flow.ops} "
        f"({module_location(module)}) ohne package_ops(flow)"
    )


def module_location(module: ModuleType) -> str:
    """Datei des geladenen Moduls, sonst sein Name."""
    return getattr(module, "__file__", None) or module.__name__


def _event_object(result: object) -> object:
    return {EVENT: result} if isinstance(result, str) else result
