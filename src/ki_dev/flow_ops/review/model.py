"""Wächter und Zähler des gemeinsamen Review-Musters.

Grenzen stehen in limits.flow, die Zähler ausschließlich in data.
Der Runner speichert beides und stellt es bei resume wieder her.
"""

from __future__ import annotations

from ki_dev.runner.protocol import RunModel

FULL_CHECKS = "full_checks"
FACTS = "facts"


COUNT = {"type": "integer", "minimum": 1}
FLOW_LIMITS = {
    "changes_rounds": 5,
    "worker_attempts": 12,
    "max_failed_corrections": 2,
    "max_stagnant_changes": 3,
}
"""Standardwerte der Ablaufgrenzen (``limits.flow``): Runden der
Änderungen, Versuche des Schreibens, abgelehnte Korrekturen und
Änderungen ohne Fortschritt."""
FLOW_LIMITS_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": list(FLOW_LIMITS),
    "properties": dict.fromkeys(FLOW_LIMITS, COUNT),
}

class ReviewModel(RunModel):
    flow_limits = FLOW_LIMITS
    flow_limits_schema = FLOW_LIMITS_SCHEMA

    def __init__(self, pending=None, data=None, limits=None):
        super().__init__(pending, data, limits)
        self.data.setdefault("rounds", 0)
        self.data.setdefault("attempts", 0)

    def full_checks(self) -> bool:
        """Der letzte Vorlauf lief vollständig (kein Teillauf)."""
        return FULL_CHECKS in (self.data.get(FACTS) or ())

    def rounds_left(self) -> bool:
        return (
            self.data["rounds"]
            < self.limits["flow"]["changes_rounds"]
        )

    def attempts_left(self) -> bool:
        return (
            self.data["attempts"]
            < self.limits["flow"]["worker_attempts"]
        )

    def count_round(self) -> None:
        self.data["rounds"] += 1

    def count_attempt(self) -> None:
        self.data["attempts"] += 1
