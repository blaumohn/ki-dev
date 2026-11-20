"""Adapter ``mock``: vorgegebene Antworten statt einer Agentensitzung.

Für Tests und Vorführungen ohne Anbieterzugang. Der Bau schreibt je
Runde eine Zeile in eine Datei des Arbeitsverzeichnisses, damit der
Nachweis eine echte Wirkung sieht; das Review spielt eine Liste von
Urteilen ab und antwortet im selben formalen JSON-Vertrag wie ein
Agent. Eine erschöpfte Liste ist ein sichtbarer Fehler, kein PASS.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from ki_dev.adapter.contract import (
    AgentTurnError,
    ReviewRequest,
    TurnPrompt,
    WorkReport,
    WorkRequest,
)
from ki_dev.adapter.executors import ExecutorSpec, Measure
from ki_dev.adapter.executors.contract import TurnResult, TurnStatus

NAME = "mock"
CAPABILITIES: frozenset[Measure] = frozenset({Measure.CALLS})


@dataclass
class MockWorker:
    spec: ExecutorSpec
    path: str = "MOCK.md"
    calls: int = 0

    def work(self, request: WorkRequest) -> WorkReport:
        self.calls += 1
        target = Path(request.task.workdir) / self.path
        with target.open("a", encoding="utf-8") as handle:
            handle.write(f"Runde {request.round_id}\n")
        return WorkReport(f"mock: {self.path} um Runde ergänzt")


@dataclass
class MockReviewer:
    """Spielt vorgegebene Review-Ereignisse ab (``PASS`` oder eine
    Befundklasse des Ablaufs, z. B. ``fix``)."""

    spec: ExecutorSpec
    events: list[str] = field(default_factory=lambda: ["PASS"])
    calls: int = 0

    def review(self, request: ReviewRequest) -> str:
        if self.calls >= len(self.events):
            raise RuntimeError("mock: keine Antwort mehr vorgegeben")
        event = self.events[self.calls]
        self.calls += 1
        refs = request.task.acceptance_criterion_refs()
        changes = event == request.vocabulary.changes
        return json.dumps(
            {
                "run_id": request.task.run_id,
                "round_id": request.round_id,
                "event": event,
                "detail": (
                    "" if event == "PASS" else "vorgegebene Antwort"
                ),
                "requirement_ref": refs[0] if changes else None,
                "answers": dict.fromkeys(
                    request.vocabulary.questions, "nichts gefunden"
                ),
                "observations": [],
            }
        )


@dataclass
class MockAnswers:
    """Spielt vorgegebene Antworten auf Übergaben ab; ``{attempt}``
    setzt die Kennung des Versuchs ein. Eine erschöpfte Liste ist ein
    sichtbarer Fehler."""

    spec: ExecutorSpec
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
