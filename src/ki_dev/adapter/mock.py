"""Adapter ``mock``: vorgegebene Antworten statt einer Agentensitzung.

Für Tests und Vorführungen ohne Anbieterzugang. Mit ``file`` schreibt
die Rolle je Übergabe eine Zeile in eine Datei im Arbeitsverzeichnis,
damit der Nachweis eine echte Wirkung sieht. Eine erschöpfte Liste ist
ein sichtbarer Fehler, kein PASS.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from ki_dev.adapter.contract import (
    AgentTurnError,
    TurnPrompt,
)
from ki_dev.adapter.executors import ExecutorSpec, Measure
from ki_dev.adapter.executors.contract import TurnResult, TurnStatus

NAME = "mock"
CAPABILITIES: frozenset[Measure] = frozenset({Measure.CALLS})


@dataclass
class MockAnswers:
    """Spielt vorgegebene Antworten auf Übergaben ab; ``{attempt}``
    setzt die Kennung des Versuchs ein. Eine erschöpfte Liste ist ein
    sichtbarer Fehler."""

    spec: ExecutorSpec
    locks_subagents = False
    answers: list[str] = field(default_factory=list)
    prompts: list[str] = field(default_factory=list)
    file: str | None = None
    position: int = 0
    run_id: str = ""
    save_position: Callable[[int], None] | None = None

    def ask(self, request: TurnPrompt) -> str:
        if self.position >= len(self.answers):
            raise AgentTurnError(TurnResult(
                TurnStatus.NONZERO_EXIT, 1, "", "", (), 0,
                error=(
                    "mock: keine Antwort mehr vorgegeben "
                    f"(Lauf {self.run_id}, "
                    f"{len(self.answers)} Antworten)"
                ),
            ))
        answer = self.answers[self.position]
        if self.file is not None:
            target = request.workdir / self.file
            with target.open("a", encoding="utf-8") as handle:
                handle.write(f"Runde {request.key}\n")
        self.prompts.append(request.prompt)
        if self.save_position is not None:
            self.save_position(self.position)
        self.position += 1
        return answer.replace("{attempt}", request.key)
