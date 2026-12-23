"""Geprüfte Ablaufdaten und ihr öffentliches Vokabular."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from importlib.resources.abc import Traversable

from ki_dev.flow.binding import Binding
from ki_dev.flow.origins import Origin
from ki_dev.flow.templates import SHIPPED

HISTORY = "@history"
PASS = "PASS"
"""Review-Ereignis ohne Befund; jede andere Antwort ist eine
Befundklasse des Ablaufs."""
FINAL_KIND = "final"
WAIT_KIND = "wait"


class Verdict(StrEnum):
    """Urteil, das eine Befundklasse auslöst; die einzige feste Liste.

    Welche Ereignisse ein Reviewer liefern darf, nennt der Ablauf
    (``finding_class``); das Urteil folgt daraus."""

    PASS = "PASS"
    CHANGES = "CHANGES"
    NEEDS_DECISION = "NEEDS_DECISION"
    ESCALATE = "ESCALATE"


class FlowError(ValueError):
    """Ablauf verletzt Schema oder Beziehungen (Programmfehler)."""


@dataclass(frozen=True)
class Turn:
    """Was eine Übergabe ausmacht: Vorlage unter
    ``flow/templates/<ABLAUF>/`` und die Kontextbausteine in ihrer
    Reihenfolge."""

    template: str
    context: tuple[str, ...] = ()
    key: str | None = None
    """Qualifizierter Schlüssel aus phase.template (phase.turn)."""


@dataclass(frozen=True)
class Operation:
    """Was der Ausführer beim Betreten eines Zustands tut (Moore).

    ``template`` und ``context`` beschreiben eine Übergabe (``turn``):
    Rollenvorlage unter ``flow/templates/<ABLAUF>/`` und die
    Kontextbausteine in ihrer Reihenfolge; was ein Baustein liefert,
    steckt der Aufrufer unter dem Namen ein.

    ``repeatable`` und ``failure`` sagen dem Ausführer, was die
    Operation für den Lauf bedeutet: ob sie nach Prozessende erneut
    laufen darf und welches Ereignis ihr technisches Scheitern ist."""

    do: str
    cond: tuple[str, ...] = ()
    template: str | None = None
    context: tuple[str, ...] = ()
    repeatable: bool = False
    failure: str | None = None
    require: tuple[str, ...] = ()
    """Bead-Felder, ohne die die Übergabe dieses Zustands formal
    unvollständig ist (z. B. ``source_refs``); prüft der Aufrufer."""
    role: str | None = None
    """Rolle, die die Übergabe bearbeitet; welcher Executor das ist,
    sagt das Profil (Rolle → Executor), nicht der Ablauf."""
    inputs: tuple[tuple[str, Origin], ...] = ()
    """Laufdaten, die die Übergabe braucht, je mit dem Zustand, der
    sie liefert (TOML ``input = { report = "work" }``); prüft der
    Aufrufer."""

    turn_key: str | None = None
    """Qualifizierter Turn-Schlüssel aus den Ablaufdaten."""

    session: str | None = None
    """``"fresh"``: jeder Aufruf beginnt eine neue Sitzung der Rolle;
    ohne Angabe gilt eine Sitzung je Rolle und Lauf."""

    questions: tuple[str, ...] | None = None
    """Auswahl aus ``Flow.review_questions`` für die Übergabe dieses
    Zustands; ``None`` = keine Angabe, es gelten alle Fragen."""

    assignment: str | None = None
    """Zustand, dessen Übergabe den Auftrag der Rolle trägt; ohne
    Angabe der eigene (Übergabe in frischer Sitzung nach Pause)."""

    @property
    def turn(self) -> Turn | None:
        """Die Übergabe dieser Operation (``None`` ohne Vorlage)."""
        if self.template is None:
            return None
        return Turn(self.template, self.context, self.turn_key)


@dataclass(frozen=True)
class State:
    id: str
    kind: str
    actor: str | None = None
    operations: tuple[Operation, ...] = ()
    purpose: str | None = None
    answer_schema: dict | None = None
    """JSON Schema der zusätzlichen Felder einer Turn-Antwort."""
    halt_questions: dict | None = None
    """Fragen am Halt beim Menschen: ``input`` nennt das Laufdatum mit
    der Liste, ``unanswered`` den Text des Pakets dazu, was eine nicht
    beantwortete Frage bedeutet."""


@dataclass(frozen=True)
class Transition:
    source: str
    event: str
    target: str
    cond: tuple[str, ...] = ()
    actions: tuple[str, ...] = ()
    escalation: str | None = None
    hint: str | None = None
    turn: Turn | None = None
    """Nachricht am Übergang: Vorlage und Kontext, wenn diese Kante die
    Übergabe bestimmt (statt der Operation des Zielzustands)."""
    inputs: tuple[tuple[str, Origin], ...] = ()
    """Laufdaten, die die Kante braucht (Wächter, Nachricht), je mit
    dem Zustand, der sie liefert; prüft der Aufrufer."""


@dataclass(frozen=True)
class Vocabulary:
    kinds: tuple[str, ...]
    events: tuple[str, ...]
    guards: tuple[str, ...] = ()
    actions: tuple[str, ...] = ()
    escalations: tuple[str, ...] = ()
    operations: tuple[str, ...] = ()
    context: tuple[str, ...] = ()
    required: Mapping[str, tuple[str, ...]] = (
        ()  # type: ignore[assignment]
    )


@dataclass(frozen=True)
class FindingClass:
    verdict: str
    text: str
    effect: str


@dataclass(frozen=True)
class Flow:
    name: str
    start: str
    final: tuple[str, ...]
    vocabulary: Vocabulary
    states: Mapping[str, State]
    transitions: tuple[Transition, ...]
    finding_classes: Mapping[str, FindingClass]
    priority: tuple[str, ...]
    pass_effect: str | None = None
    """Wirkung von PASS für den Reviewer; nur Abläufe mit
    Befundklassen tragen sie."""
    review_questions: Mapping[str, str] = field(default_factory=dict)
    """Katalog der Prüffragen (id → Text); welche Fragen eine Übergabe
    stellt und ihre Antwort beantwortet (Feld ``answers``, dazu
    ``observations``), sagt :meth:`questions_for`; ohne Fragen kennt
    der Vertrag beide Felder nicht."""
    criteria_markers: tuple[str, ...] = ()
    """Marken (``[error]``), von denen die Abnahmekriterien eines
    Auftrags beim Lesen des Beads je mindestens eine tragen müssen."""
    model_tiers: tuple[str, ...] = ()
    """Zulässige Werte der Modellstufe eines Beads
    (``metadata.handoff.model_tier``), kleinste zuerst."""
    templates: str = ""
    """Vorlagensatz unter ``templates/<SATZ>/`` neben der Ablaufdatei;
    leer = ``name``. Mehrere Abläufe eines Pakets teilen einen Satz."""
    # Modul, das die Operationen dieses Ablaufs umsetzt (Ops des
    # Pakets): ``./PFAD`` relativ zur Ablaufdatei oder ein Modulname;
    # fehlt es, ist der Ablauf nur Daten (z. B. Diagramm).
    ops: str | None = None
    root: Traversable = SHIPPED
    """Verzeichnis der Ablaufdatei: Wurzel für Vorlagen, eigene Muster
    und ``ops = "./…"``; mitgeliefert ist es ``ki_dev/flow``."""
    statechart: Mapping[str, object] = field(default_factory=dict)
    """FSM-Kern im nativen Format der Bibliothek (``ki_dev.fsm``);
    ``states`` und ``transitions`` sind seine flache Sicht."""
    edges: Mapping[tuple[str, int, str], Transition] = field(
        default_factory=dict, compare=False, repr=False
    )
    """Kante der Sicht je Kante der Bibliothek (:meth:`edge`)."""

    phases: tuple[str, ...] = ()
    """Deklarierte Phasen, auch solche ohne Übergabevorlagen."""
    phase_feedback: Mapping[str, Mapping[str, int]] = field(
        default_factory=dict
    )
    bindings: Mapping[str, Binding] = field(default_factory=dict)
    base_max_chars: int | None = None
    """Basisgrenze der Übergaben aus ``[handoff]``; ``None``: die
    Grenze des Repos."""
    pattern_ops: str | None = None
    """Ops-Modul der Musterkataloge, wenn der Ablauf ein eigenes
    ``ops`` nennt; Grundlage des Standard-Paketvertrags."""

    write_events: Mapping[str, Mapping[str, str]] = field(
        default_factory=dict
    )
    """Antwortregeln der Schreibereignisse aus ``write_event``."""

    roles: Mapping[str, Mapping[str, str]] = field(default_factory=dict)

    def outgoing(self, state: str) -> tuple[Transition, ...]:
        self.state(state)
        return tuple(t for t in self.transitions if t.source == state)

    def candidates(
        self, state: str, flow_event: str
    ) -> tuple[Transition, ...]:
        """Übergänge für (zustand, ereignis) in Prüfreihenfolge."""
        return tuple(
            t for t in self.outgoing(state) if t.event == flow_event
        )

    def operation(
        self, state: str, holds: Callable[[str], bool]
    ) -> Operation | None:
        """Was beim Betreten von ``state`` auszuführen ist (Moore): die
        erste Operation, deren Wächter gelten (``holds`` wertet einen
        Wächternamen aus); ``None`` für Halt und Ende."""
        for operation in self.state(state).operations:
            if all(
                holds(name.removeprefix("!")) != name.startswith("!")
                for name in operation.cond
            ):
                return operation
        return None

    def edge(self, owner: str, index: int, source: str) -> Transition:
        """Kante der Sicht zu einer Kante, die die Bibliothek genommen
        hat: deklariert in ``owner`` an Stelle ``index``, genommen in
        ``source``."""
        return self.edges[(owner, index, source)]

    def state(self, state: str) -> State:
        try:
            return self.states[state]
        except KeyError:
            raise FlowError(
                f"unbekannter Zustand: {state}"
            ) from None

    def questions_for(self, state: str) -> Mapping[str, str]:
        """Prüffragen der Übergabe von ``state`` in Katalogreihenfolge;
        ohne Auswahl an der Operation der ganze Katalog. Die einzige
        Ableitung „Fragen eines Zustands“."""
        for operation in self.state(state).operations:
            if operation.questions is not None:
                return {
                    name: text
                    for name, text in self.review_questions.items()
                    if name in operation.questions
                }
        return self.review_questions

    # --- Review-Vokabular: PASS und die Befundklassen ---------------

    def review_events(self) -> tuple[str, ...]:
        """Erlaubte Review-Antworten: PASS, dann die Befundklassen in
        Vorrangreihenfolge."""
        return (PASS, *self.priority)

    def verdict(self, event: str) -> Verdict:
        """Urteil zu einem Review-Ereignis."""
        if event == PASS:
            return Verdict.PASS
        if event not in self.finding_classes:
            raise FlowError(f"kein Review-Ereignis: {event}")
        return Verdict(self.finding_classes[event].verdict)

    def events_with(self, verdict: Verdict) -> tuple[str, ...]:
        """Review-Ereignisse mit diesem Urteil, in
        Vorrangreihenfolge."""
        return tuple(
            event
            for event in self.review_events()
            if self.verdict(event) is verdict
        )

    def strongest(self, classes: Iterable[str]) -> str:
        """PASS ohne Befunde, sonst die stärkste Klasse nach
        priority."""
        found = set(classes)
        unknown = found - set(self.priority)
        if unknown:
            raise FlowError(
                f"unbekannte Befundklasse: {', '.join(sorted(unknown))}"
            )
        for name in self.priority:
            if name in found:
                return name
        return PASS

    def unbound_changes_event(self) -> str:
        """Ereignis für CHANGES ohne gültige Kriteriumsbindung: die
        stärkste Klasse mit NEEDS_DECISION (der Mensch klärt)."""
        events = self.events_with(Verdict.NEEDS_DECISION)
        if not events:
            raise FlowError(
                f"{self.name}: keine Befundklasse mit NEEDS_DECISION"
            )
        return events[0]


