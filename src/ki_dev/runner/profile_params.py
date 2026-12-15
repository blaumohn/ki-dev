"""Profilwerte an den Startwerten ihrer Bindung prüfen."""

from collections.abc import Mapping

from ki_dev.flow.binding import PARAMS_SCHEMA, Binding, ParamValue

OVERRIDE_SCHEMA = {
    "type": "object",
    "additionalProperties": PARAMS_SCHEMA,
}


class ProfileError(ValueError):
    """Ungültiges Profil; Diagnosen nennen Feldpfade, keine Werte."""


def validate_params(
    overrides: Mapping[str, Mapping[str, ParamValue]],
    bindings: Mapping[str, Binding],
) -> None:
    for name, values in overrides.items():
        path = f"params.{name}"
        binding = bindings.get(name)
        if binding is None or not binding.params:
            field = f"{path}.{next(iter(values))}" if values else path
            reason = (
                "unbekannte Operation" if binding is None
                else "keine Startwerte"
            )
            raise ProfileError(f"{field}: {reason}")
        for key, value in values.items():
            if key not in binding.params:
                raise ProfileError(f"{path}.{key}: kein Startwert")
            if not _same_type(binding.params[key], value):
                raise ProfileError(f"{path}.{key}: anderer Typ")


def _same_type(start: ParamValue, value: ParamValue) -> bool:
    if isinstance(start, list):
        return isinstance(value, list) and all(
            isinstance(item, str) for item in value
        )
    expected = type(start)
    allowed = (float, int) if expected is float else (expected,)
    return type(value) in allowed
