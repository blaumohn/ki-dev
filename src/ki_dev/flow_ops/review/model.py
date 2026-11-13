"""Wächter und Zähler des gemeinsamen Review-Musters.

Grenzen stehen in limits.flow, die Zähler ausschließlich in data.
Der Runner speichert beides und stellt es bei resume wieder her.
"""

from __future__ import annotations

from ki_dev.runner.protocol import RunModel

FULL_CHECKS = "full_checks"
FACTS = "facts"


class ReviewModel(RunModel):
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
