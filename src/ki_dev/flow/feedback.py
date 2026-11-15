"""Phasengrenzen für Rückmeldungen gegen die Übergabegrenze prüfen."""

from pathlib import Path

from ki_dev.flow.contract import FlowError
from ki_dev.handoff_limit_config import (
    LimitConfigInvalidError,
    LimitConfigReadError,
    load_base_max_chars,
)

FEEDBACK_SCHEMA = {
    "type": "object",
    "additionalProperties": {"type": "integer", "exclusiveMinimum": 0},
}


def load_phase_feedback(raw: dict, project_root: Path) -> dict:
    """Explizite Grenzen mit der Basisgrenze des Projekts prüfen."""
    limits = {
        phase["id"]: phase["feedback"]
        for phase in raw.get("phase", ())
        if "feedback" in phase
    }
    if any(limits.values()):
        try:
            base = load_base_max_chars(project_root)
        except (LimitConfigInvalidError, LimitConfigReadError) as exc:
            raise FlowError(f"{raw['name']}.toml: {exc}") from exc
        check_phase_feedback(raw["name"], limits, base)
    return limits


def check_phase_feedback(name: str, limits: dict, base: int) -> None:
    """Explizite Phasengrenzen müssen Platz in der Basis lassen."""
    for phase, kinds in limits.items():
        for kind, limit in kinds.items():
            label = f"{name}.toml: Phase {phase}: feedback.{kind}"
            # JSON Schema akzeptiert 3000.0; der Vertrag verlangt int.
            if isinstance(limit, float):
                raise FlowError(
                    f"{label}: muss eine positive ganze Zahl sein"
                )
            if limit >= base:
                raise FlowError(
                    f"{label}: Phasengrenze {limit} muss kleiner als "
                    f"base_max_chars {base} sein"
                )
