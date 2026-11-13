"""Typisierte Ereignisse des auslaufenden Implement-Ausführers."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import ClassVar

from ki_dev.deltas import StepDeltaAssessment


@dataclass(frozen=True)
class Event:
    """Basis aller typisierten Ereignisse der V0-Maschine.

    ``flow_event`` ist der Name im Ablauf (``implement.toml``),
    abgeleitet aus dem Klassennamen: ``ControllerTask`` →
    ``controller_task``. Review-Urteile des Controllers tragen
    stattdessen das Review-Ereignis des Ablaufs (``PASS`` oder eine
    Befundklasse), damit Antwort und Kante dasselbe Wort benutzen.
    """

    flow_event: ClassVar[str] = ""

    def __init_subclass__(
        cls, flow_event: str | None = None, **kwargs: object
    ) -> None:
        super().__init_subclass__(**kwargs)
        snake = re.sub(r"(?<!^)(?=[A-Z])", "_", cls.__name__)
        cls.flow_event = flow_event or snake.lower()


@dataclass(frozen=True)
class ControllerTask(Event):
    """Controller beauftragt einen begrenzten Worker-Zyklus.

    Zulaessig als erste Beauftragung und ebenso als naechster
    begrenzter Auftrag nach einem geprueften Worker-Ergebnis
    (Quellen-Bead ki-dev-ablauf-74lc, Planerausgabe 1, Form C).
    """

    task: str

    def __post_init__(self) -> None:
        _require_text(self.task, "ControllerTask.task")


@dataclass(frozen=True)
class ControllerChanges(Event, flow_event="fix"):
    """Controller beanstandet und fordert eine Korrekturrunde."""

    objection: str

    def __post_init__(self) -> None:
        _require_text(self.objection, "ControllerChanges.objection")


@dataclass(frozen=True)
class ControllerNeedsDecision(Event, flow_event="decision"):
    """Controller fehlt eine fachliche Entscheidung."""

    question: str

    def __post_init__(self) -> None:
        _require_text(self.question, "ControllerNeedsDecision.question")


@dataclass(frozen=True)
class ControllerEscalate(Event, flow_event="escalate"):
    """Controller kann nicht zuverlaessig automatisch fortfahren."""

    cause: str

    def __post_init__(self) -> None:
        _require_text(self.cause, "ControllerEscalate.cause")


@dataclass(frozen=True)
class ControllerPass(Event, flow_event="PASS"):
    """Controller nimmt das gepruefte Ergebnis fachlich an.

    ``PASS`` ist ein Qualitaetsurteil, aber kein Laufabschluss.
    """


@dataclass(frozen=True)
class WorkerCompleted(Event):
    """Worker-Turn endete normal und ohne Sonderfallmeldung.

    Das fachliche Ergebnis ist nicht die Behauptung des Workers,
    sondern die anschliessend beobachtete Wirkung.
    """


@dataclass(frozen=True)
class WorkerNeedsDecision(Event):
    """Worker fehlt eine fachliche Entscheidung."""

    question: str

    def __post_init__(self) -> None:
        _require_text(self.question, "WorkerNeedsDecision.question")


@dataclass(frozen=True)
class WorkerEscalate(Event):
    """Worker kann den Zustand nicht zuverlaessig weiterbearbeiten."""

    cause: str

    def __post_init__(self) -> None:
        _require_text(self.cause, "WorkerEscalate.cause")


@dataclass(frozen=True)
class WorkerProcessError(Event):
    """Der Worker-Turn scheiterte technisch am Prozess."""

    detail: str

    def __post_init__(self) -> None:
        _require_text(self.detail, "WorkerProcessError.detail")


@dataclass(frozen=True)
class RunStarted(Event):
    """Der Lauf beginnt mit der ersten Controller-Pruefung."""


@dataclass(frozen=True)
class WorkerInputsPrepared(Event):
    """Git- und ``bd``-/Dolt-Basisreferenzen sind festgehalten."""


@dataclass(frozen=True)
class StepResultCaptured(Event):
    """Ergebnisreferenzen und Schrittdelta sind bewertet.

    Ein leerer Delta ohne Worker-Sonderfall ist kein Erfolg. Der Fall
    :data:`StepDeltaAssessment.EMPTY_WITH_SIGNAL` ist hier
    ausgeschlossen, weil ein Worker-Sonderfall bereits ein eigenes
    Ereignis in ``WORKER_STEP`` ist.
    """

    assessment: StepDeltaAssessment

    def __post_init__(self) -> None:
        if not isinstance(self.assessment, StepDeltaAssessment):
            raise TypeError(
                "StepResultCaptured.assessment muss ein "
                "StepDeltaAssessment sein"
            )
        if self.assessment is StepDeltaAssessment.EMPTY_WITH_SIGNAL:
            raise ValueError(
                "Ein Worker-Sonderfall ist ein eigenes Ereignis, "
                "kein Bewertungsergebnis von StepResultCaptured"
            )


@dataclass(frozen=True)
class CheckpointRecorded(Event):
    """Der technische Schritt-Checkpoint ist gesetzt."""


@dataclass(frozen=True)
class ProtocolError(Event):
    """Die Agentenausgabe erfuellte den Nachrichtenvertrag nicht."""

    detail: str

    def __post_init__(self) -> None:
        _require_text(self.detail, "ProtocolError.detail")


@dataclass(frozen=True)
class ReviewedResultFrozen(Event):
    """Basis-, Review-Commit und Review-Baum sind eingefroren."""


@dataclass(frozen=True)
class HistoryFinalized(Event):
    """Die Zielgeschichte ist nach fester Regel erzeugt."""


@dataclass(frozen=True)
class FinalResultVerified(Event):
    """Ergebnis der Ziel- und Baumidentitaetspruefung.

    ``ok`` muss ein echter ``bool`` sein. Ein truthy Ersatzwert darf
    das Sicherheitsgate der Finalisierung nicht passieren koennen.
    """

    ok: bool

    def __post_init__(self) -> None:
        _require_bool(self.ok, "FinalResultVerified.ok")


@dataclass(frozen=True)
class IntegrationCompleted(Event):
    """Ergebnis der Fast-forward-Integration.

    ``ok`` muss ein echter ``bool`` sein; dies ist das letzte Gate
    vor ``PASSED``.
    """

    ok: bool

    def __post_init__(self) -> None:
        _require_bool(self.ok, "IntegrationCompleted.ok")


@dataclass(frozen=True)
class FinalizationError(Event):
    """Unerwarteter Fehler auf dem Abschlussweg."""

    detail: str

    def __post_init__(self) -> None:
        _require_text(self.detail, "FinalizationError.detail")


@dataclass(frozen=True)
class ProcessError(Event):
    """Eine Maschinenoperation außerhalb des Worker-Turns scheiterte
    technisch (Vorbereitung, Nachweis, Review-Aufruf)."""

    detail: str

    def __post_init__(self) -> None:
        _require_text(self.detail, "ProcessError.detail")


@dataclass(frozen=True)
class ExecutionStopped(Event):
    """Der Ausführer hält aus technischem Schutz an (Kontext- oder
    Kontingentgrenze, fehlgeschlagener Agentenaufruf)."""

    detail: str

    def __post_init__(self) -> None:
        _require_text(self.detail, "ExecutionStopped.detail")


@dataclass(frozen=True)
class ResumeRequested(Event):
    """Der Mensch hat entschieden; wohin es weitergeht, sagt der
    Ablauf (aus ``waiting_decision``)."""


@dataclass(frozen=True)
class DecisionTaken(Event):
    """Fortsetzen mit Entscheidung des Menschen (Antwort oder
    geänderter Auftrag), nach jedem Halt; der Ablauf bleibt im
    Zustand, in dem er fortsetzt."""


def _require_text(value: str, label: str) -> None:
    """Pflichtangabe: vorhandener, nicht leerer Text."""
    if not isinstance(value, str):
        raise TypeError(f"{label} muss ein str sein")
    if not value.strip():
        raise ValueError(f"{label} darf nicht leer sein")


def _require_bool(value: object, label: str) -> None:
    """Pflichtangabe: echter ``bool``, kein truthy Ersatzwert."""
    if not isinstance(value, bool):
        raise TypeError(f"{label} muss ein echter bool sein")
