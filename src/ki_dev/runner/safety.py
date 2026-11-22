"""Laufweite Verbrauchsgrenzen und Validierung gespeicherter Belege."""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class SafetyLimits:
    """Laufweite Verbrauchsgrenzen.

    ``min_remaining_percent`` ist eine eigenstaendige, vom
    Aufgabenbudget unabhaengige Schutzreserve des Kontokontingents
    (Schwellenwert, nicht Messwert): sie haelt an, sobald fuer eine
    Rolle noch so wenig Fuenfstundenkontingent uebrig ist, unabhaengig
    davon, wie viel diese Aufgabe selbst schon verbraucht hat. Das
    davon getrennte Aufgaben-Delta-Budget lebt pro Rolle in
    ``TurnBudget.max_usage_delta_percentage_points``
    (ki-dev-ablauf-dqv).
    """

    max_agent_calls: int = 6
    max_fresh_tokens: int = 1_000_000
    max_claude_cost_usd: float = 3.0
    max_failed_corrections: int = 2
    max_stagnant_changes: int = 3
    min_remaining_percent: float = 10.0

    def __post_init__(self) -> None:
        for name in (
            "max_agent_calls",
            "max_fresh_tokens",
            "max_failed_corrections",
            "max_stagnant_changes",
        ):
            if (
                type(getattr(self, name)) is not int
                or getattr(self, name) < 1
            ):
                raise ValueError(
                    f"{name} muss eine positive Ganzzahl sein"
                )
        cost = self.max_claude_cost_usd
        if (
            type(cost) not in (int, float)
            or not math.isfinite(cost)
            or cost <= 0
        ):
            raise ValueError(
                "max_claude_cost_usd muss positiv und endlich sein"
            )
        remaining = self.min_remaining_percent
        if (
            type(remaining) not in (int, float)
            or not math.isfinite(remaining)
            or not (0 <= remaining < 100)
        ):
            raise ValueError(
                "min_remaining_percent muss in [0, 100) liegen"
            )


class SafetyStop(RuntimeError):
    """Die naechste kostenpflichtige Operation ist nicht freigegeben."""


def validate_usage(usage: object) -> None:
    if not isinstance(usage, dict):
        raise SafetyStop(
            "Abgleich braucht einen Verbrauchsnachweis (usage)"
        )
    for key in (
        "input_tokens",
        "output_tokens",
        "cache_read_input_tokens",
        "cache_creation_input_tokens",
    ):
        value = usage.get(key)
        if type(value) is not int or value < 0:
            raise SafetyStop(f"Ungueltiger Verbrauch: {key}")
    if "cost_usd" in usage:
        value = usage["cost_usd"]
        if (
            type(value) not in (int, float)
            or not math.isfinite(value)
            or value < 0
        ):
            raise SafetyStop("Ungueltiger Verbrauch: cost_usd")
