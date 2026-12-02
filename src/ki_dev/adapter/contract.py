"""Vertrag zwischen Ausführer und Adaptern.

Ein Adapter bekommt eine Übergabe (:class:`TurnPrompt`: Kennung des
Versuchs und fertiger Text) und liefert den Rohtext der Antwort. Wie er
das tut (Claude, Codex, Mensch als Bote, Mock), bleibt hinter diesem
Vertrag verborgen; Ablaufwissen hat er nicht.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from ki_dev.adapter.executors.contract import (
    Access,
    ContextMeasurement,
    ExecutorSpec,
    TurnResult,
)
from ki_dev.adapter.executors.quota_contract import (
    QuotaMeasurement,
)


class AnswerPending(Exception):
    """Die Eingabe ist übergeben, die Antwort des Transports fehlt noch
    (z. B. Bote ohne Antwort). Halt des Ausführers, kein
    Ablaufzustand: die Operation läuft nach ``resume`` erneut."""


class AgentProtocolError(ValueError):
    """Agentenausgabe verletzt den formalen Antwortvertrag."""


class AgentTurnError(RuntimeError):
    """Agentenaufruf ohne Erlaubnis zur automatischen Wiederholung."""

    def __init__(self, result: TurnResult) -> None:
        self.result = result
        super().__init__(
            "; ".join(
                filter(
                    None,
                    (
                        result.error or result.status.value,
                        result.stderr[:2000],
                    ),
                )
            )
        )


class QuotaExhausted(AgentTurnError):
    """Der Executor meldet ein erreichtes Kontolimit
    (``TurnResult.quota_exhausted``); wann es zurückgesetzt wird,
    steht in ``result.quota_resets``."""


@dataclass(frozen=True)
class TurnPrompt:
    """Eine Übergabe an eine Sitzung, unabhängig von Rolle und Ablauf:
    ``key`` ist die Kennung des Versuchs (bindet die Antwort),
    ``prompt`` der fertige Text aus der Deklaration des Ablaufs."""

    key: str
    prompt: str
    workdir: Path
    env: Mapping[str, str] = field(default_factory=dict)
    output_schema: Mapping[str, object] | None = None
    access: Access | None = None
    process: Callable[..., TurnResult] | None = None


class Measurable(Protocol):
    """Sitzung, die ihren Kontext und das Kontingent misst (nur
    Messwerte, keine Entscheidung). Ein Executor, dessen ``spec``
    Messungen deklariert, implementiert es; manual und mock
    deklarieren keine."""

    def measure_context(self) -> ContextMeasurement | None:
        """``None``: die Sitzung ist noch nicht angelegt, es gibt
        keinen Kontext zu messen."""
        ...

    def measure_quota(self) -> QuotaMeasurement: ...


class TurnExecutor(Protocol):
    """Bearbeitet eine Übergabe und liefert die formale Antwort als
    Text; fehlt sie noch (Bote), meldet er :class:`AnswerPending`."""

    spec: ExecutorSpec
    locks_subagents: bool
    """Der Transport sperrt Unter-Agenten technisch; nur dann
    verzichtet die Übergabe auf die Bitte, keine zu starten."""

    def ask(self, request: TurnPrompt) -> str: ...
