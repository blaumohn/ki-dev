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
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType

from ki_dev.flow.binding import (
    EVENT,
    Binding,
    OperationSpec,
    ParamValue,
)
from ki_dev.flow.model import Flow, FlowError


@dataclass(frozen=True)
class Context:
    """Eingaben und wirksame Parameter der Bindung."""

    workdir: Path
    inputs: Mapping[str, object]
    params: Mapping[str, ParamValue] = field(default_factory=dict)


@dataclass(frozen=True)
class PackageFunction:
    function: Callable[[Context], object]
    binding: Binding

    def spec(
        self, workdir: Path, overrides: Mapping[str, ParamValue]
    ) -> OperationSpec:
        """Operation mit Arbeitsordner und Parametern dieses Laufs."""
        params = {**(self.binding.params or {}), **overrides}

        def execute(*args: object) -> object:
            inputs = dict(zip(self.binding.input, args, strict=True))
            context = Context(workdir, inputs, dict(params))
            return _event_object(self.function(context))

        return OperationSpec(
            execute,
            {"type": "array"},
            {"type": "object"},
        )


def package_functions(
    flow: Flow, module: ModuleType, *, pattern: bool
) -> dict[str, PackageFunction]:
    """Funktionen je Bindung des Ablaufs; eine fehlende
    ist ein Ladefehler mit Paketpfad und Name. Ohne Musterkatalog
    (``pattern``) muss jede Bindung eine Funktion nennen."""
    found: dict[str, PackageFunction] = {}
    inputs: dict[str, tuple[str, ...]] = {}
    for name, binding in flow.bindings.items():
        if "." in binding.do and pattern:
            continue
        function = getattr(module, binding.do, None)
        if "." in binding.do or not callable(function):
            raise FlowError(
                f"{_label(flow, module)}: op.{name}.do {binding.do} "
                "ist keine Funktion des Moduls"
            )
        known = inputs.setdefault(binding.do, binding.input)
        if known != binding.input:
            raise FlowError(
                f"{_label(flow, module)}: op.{name}.input weicht von "
                f"einer anderen Bindung von {binding.do} ab"
            )
        found[name] = PackageFunction(function, binding)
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
