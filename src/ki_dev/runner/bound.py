"""Ausführung gebundener Operationen mit geprüften Nutzdaten."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict

from ki_dev.flow.binding import (
    BINDING_SCHEMA,
    Binding,
    BindingError,
    OperationSpec,
    project,
    validate,
)


class BoundOperations:
    def __init__(
        self,
        bindings: Mapping[str, Binding],
        catalog: Mapping[str, OperationSpec],
        *,
        binding_specs: Mapping[str, OperationSpec] | None = None,
    ) -> None:
        self.bindings = bindings
        self.catalog = catalog
        self._binding_specs = binding_specs or {}
        for name, binding in bindings.items():
            raw = {
                k: v
                for k, v in asdict(binding).items()
                if v is not None and k != "events"
            }
            raw["input"] = list(binding.input)
            if binding.events:
                raw["events"] = list(binding.events)
            validate(raw, BINDING_SCHEMA, f"op.{name}")
            if (
                name not in self._binding_specs
                and binding.do not in catalog
            ):
                raise BindingError(
                    f"op.{name}.do: unbekannte Operation"
                )

    def prepare(self, data: dict[str, object]) -> None:
        """Deklarierte Eingaben vor dem ersten Turn vervollständigen.

        Externe Erfassung bleibt außerhalb der Zustandsmaschine;
        explizite Eingaben haben Vorrang vor Katalog-Defaults.
        """
        for name, binding in self.bindings.items():
            defaults = self._spec(name).input_defaults or {}
            for key in binding.input:
                if data.get(key) is None and key in defaults:
                    data[key] = defaults[key]()

    def execute(self, name: str, data: Mapping[str, object]) -> object:
        args = self.inputs(name, data)
        spec = self._spec(name)
        artifact = spec.execute(*args)
        self.accept(name, artifact)
        return artifact

    def inputs(self, name: str, data: Mapping[str, object]) -> list:
        binding = self.bindings[name]
        args = []
        for key in binding.input:
            if key not in data:
                raise BindingError(f"op.{name}.input.{key}: fehlt")
            args.append(data[key])
        spec = self._spec(name)
        validate(args, spec.input_schema, f"op.{name}.input")
        return args

    def accept(self, name: str, artifact: object) -> tuple[dict, str]:
        """Auch persistierte Artefakte vor ihrer Übernahme prüfen."""
        binding = self.bindings[name]
        spec = self._spec(name)
        validate(artifact, spec.output_schema, f"op.{name}.output")
        if spec.normalize is not None:
            artifact = spec.normalize(artifact)
        event = binding.success
        if event is None:
            validate(
                artifact,
                {
                    "type": "object",
                    "required": ["event"],
                    "properties": {
                        "event": {"enum": list(binding.events)}
                    },
                },
                f"op.{name}.output",
            )
            event = artifact["event"]
        update = (
            {binding.output: artifact}
            if isinstance(binding.output, str)
            else project(artifact, binding.output)
        )
        return update, event

    def _spec(self, name: str) -> OperationSpec:
        if name in self._binding_specs:
            return self._binding_specs[name]
        return self.catalog[self.bindings[name].do]
