"""Projektion eines Paketlaufs auf eine Übergabe.

Position und Antworten kommen aus dem Aufruf. PackageRunner führt
seinen temporären Lauf aus; Paket-Ops liefern Eingaben und Übergaben.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple, cast

from ki_dev.adapter.contract import AnswerPending, TurnPrompt
from ki_dev.adapter.registry import executor_specs
from ki_dev.flow.binding import BindingError, ParamValue
from ki_dev.flow.model import Flow, Transition
from ki_dev.flow.run_data import apply_turn_update, with_turn_update
from ki_dev.fsm import TransitionNotAllowed
from ki_dev.handoff.boundary import handoff_checks
from ki_dev.handoff.options import (
    NO_PREFLIGHT_OPTIONS,
    PreflightRequest,
)
from ki_dev.handoff.package import (
    AnswerError,
    Call,
    FunctionOps,
    PackageOps,
)
from ki_dev.handoff.rendering import (
    Guidelines,
    Rendering,
    missing_input,
)
from ki_dev.handoff.turn import require_valid
from ki_dev.handoff_limit_config import load_base_max_chars
from ki_dev.ops.checks.options import PreflightOptionError
from ki_dev.ops.checks.preflight import PreflightConfigError
from ki_dev.ops.checks.source import resolve_preflight
from ki_dev.ops.context.beads_reader import read_issue
from ki_dev.run_store import RunStore
from ki_dev.runner.bound import BoundOperations
from ki_dev.runner.call_schema import role_of
from ki_dev.runner.dispatch import Dispatch
from ki_dev.runner.handoff import Handoff
from ki_dev.runner.package import PackageRunner
from ki_dev.runner.session_handoff import held_guards


class Output(NamedTuple):
    """Ausgabe eines Aufrufs: Text, Exitcode und der Zustand, in dem
    der Lauf hält oder endet."""

    text: str
    exit_code: int
    state: str


@dataclass
class Messenger:
    """Der Mensch als Bote (Executor manual): beantwortet die erste
    Übergabe mit der Antwort dieses Aufrufs, die nächste gibt der Bote
    aus (der Lauf hält)."""

    answer: str | None = None
    handed: TurnPrompt | None = None
    spec: object = field(
        default_factory=lambda: executor_specs()["manual"]
    )

    def ask(self, request: TurnPrompt) -> str:
        if self.answer is not None:
            answer, self.answer = self.answer, None
            return answer
        self.handed = request
        raise AnswerPending(f"Übergabe {request.key} ausgegeben")


@dataclass(frozen=True)
class Request:
    """Was der Aufruf nennt: Bead, Zustand, die Antworten je Zustand
    in Aufrufreihenfolge und die Optionen des Vorlaufs."""

    bead_id: str
    position: str
    answers: Sequence[tuple[str, str]] = ()
    preflight: PreflightRequest = NO_PREFLIGHT_OPTIONS

    @property
    def answer(self) -> str | None:
        """Die Antwort auf die Übergabe in ``position``, falls
        mitgegeben."""
        return next(
            (raw for s, raw in self.answers if s == self.position), None
        )

    @property
    def earlier(self) -> list[tuple[str, str]]:
        """Antworten früherer Zustände: Laufdaten von weiter vorn."""
        return [
            (s, raw) for s, raw in self.answers if s != self.position
        ]


def step_output(
    request: Request,
    flow: Flow,
    ops: PackageOps,
    guidelines: Guidelines,
) -> Output:
    """Übergabe in ``request.position`` (ohne Antwort dort) oder die
    nächste nach ihrer Antwort. Die Basisgrenze wird vor jedem
    Beads-Zugriff gelesen."""
    limit = load_base_max_chars(Path.cwd())
    issue = read_issue(request.bead_id, Path.cwd())
    require_valid(issue, flow, request.position)
    call = Call(
        issue, request.preflight, request.position,
        request.answer is not None,
    )
    package = Package.create(flow, ops, call)
    rendering = Rendering(
        partial(read_issue, request.bead_id, Path.cwd()), flow, ops,
        guidelines, limit, checks=handoff_checks(
            flow, partial(resolve_preflight, Path.cwd(), call.checks),
            call.preflight,
        ),
    )
    messenger = Messenger(request.answer)
    result = package.run(request, rendering, messenger)
    return _output(rendering, messenger, result)


@dataclass
class Package:
    """Ablauf und Ops des Pakets für diesen Aufruf, mit den
    eingesteckten Katalogoperationen; ``answered`` ist das Ereignis,
    das die Antwort dieses Aufrufs brachte (Zustand, Ereignis)."""

    flow: Flow
    ops: PackageOps
    call: Call
    bound: BoundOperations
    answered: tuple[str, str] | None = None

    @classmethod
    def create(
        cls, flow: Flow, ops: PackageOps, call: Call, *,
        params: Mapping[str, Mapping[str, ParamValue]] | None = None,
    ) -> Package:
        used = {b.do for b in flow.bindings.values()}
        bound = BoundOperations(
            flow.bindings,
            {k: v for k, v in ops.catalog(call).items() if k in used},
            binding_specs=ops.binding_specs(params or {})
            if isinstance(ops, FunctionOps) else None,
        )
        return cls(flow, ops, call, bound)

    def run(
        self,
        request: Request,
        rendering: Rendering,
        messenger: Messenger,
    ) -> Mapping[str, object]:
        """Ein Lauf nur für diesen Aufruf, ab ``request.position`` mit
        den Laufdaten aus früheren Antworten."""
        # Wie beim Start über die CLI kennt der Lauf seinen Bead.
        data: dict[str, object] = {"bead_id": request.bead_id}
        for state, raw in request.earlier:
            apply_turn_update(
                data, self.earlier(state, raw, data),
                keep_none=not self._is_turn(state),
            )
        # Eine vorliegende manuelle Antwort vor dem Runner prüfen:
        # Protokoll-Wiederholungen gelten für laufende Executoren,
        # der Bote braucht bei ungültigen Dateien sofort Exit 2.
        if request.answer is not None:
            handoff = Handoff(request.position, "", data)
            update, event = self.ops.read(
                self.call, handoff, request.answer
            )
            self.check_edge(
                request.position, event, with_turn_update(data, update)
            )
        with TemporaryDirectory(prefix="ki-dev-handoff-") as root:
            store = RunStore(Path(root), request.bead_id)
            runner = PackageRunner(
                self.flow, self.bound, store,
                model=self.ops.model,
                input_errors=(
                    PreflightConfigError,
                    PreflightOptionError,
                    AnswerError,
                ),
                turns=self.dispatch(rendering, messenger, store),
                flow_limits=self.ops.flow_limits,
                flow_limits_schema=self.ops.flow_limits_schema,
            )
            try:
                result = runner.start(data, request.position)
            except TransitionNotAllowed as exc:
                # Ohne Antwort dieses Aufrufs ist es ein Programmfehler.
                if self.answered is None:
                    raise
                raise self._refused(*self.answered) from exc
            # Wächter am Laufmodell für die Ausgabe nach dem Lauf.
            guards = held_guards(self.flow, runner.model)
            return {**result, "guards": guards}

    def _refused(self, state: str, event: str) -> AnswerError:
        """Die Kantenwahl der Bibliothek wies das Ereignis der Antwort
        ab: kein Wächter seiner Kanten gilt. Genannt werden die Wächter
        der ersten Kante (Hauptweg); weitere Kanten desselben
        Ereignisses sind Nebenwege mit eigenem Wächter."""
        primary, *_ = self.flow.candidates(state, event)
        guards = sorted(set(primary.cond))
        return AnswerError(
            f"Antwort in {state}: Ereignis {event} nicht erlaubt "
            f"(Wächter {', '.join(guards)})"
        )

    def _is_turn(self, state: str) -> bool:
        """Ob die Antwort in ``state`` eine Übergabe beantwortet (keine
        Katalogoperation)."""
        return not any(
            op.do in self.bound.bindings
            for op in self.flow.state(state).operations
        )

    def earlier(
        self, state: str, raw: str, data: Mapping[str, object]
    ) -> dict:
        """Laufdaten aus der Antwort eines früheren Zustands, gedeutet
        wie beim Ausführer: eine Übergabe von den Ops, eine
        Katalogoperation über ihre Bindung (ihr Ergebnis). Nachgeprüft
        wird nichts; der Mensch verantwortet die Datei."""
        operation = next(
            (
                op.do
                for op in self.flow.state(state).operations
                if op.do in self.bound.bindings
            ),
            None,
        )
        if operation is None:
            handoff = Handoff(state, "", dict(data))
            return self.ops.read(self.call, handoff, raw)[0]
        try:
            return self.bound.accept(operation, json.loads(raw))[0]
        except (json.JSONDecodeError, BindingError) as exc:
            raise AnswerError(
                f"Antwort von {state} ungültig: {exc}"
            ) from exc

    def dispatch(
        self, rendering: Rendering, messenger: Messenger,
        store: RunStore,
    ) -> Dispatch:
        """Jede Rolle über den Boten; die Ops deuten die Antwort, der
        Ablauf muss die Kante ihres Ereignisses nehmen können."""

        def render(handoff: Handoff) -> str:
            # Eine Vorab-Antwort braucht keinen Text: die Übergabe,
            # auf die sie antwortet, gab ein früherer Aufruf aus.
            if messenger.answer is not None:
                return ""
            return rendering.text(
                handoff.state, handoff.data, handoff.path,
                guards=handoff.guards, relay=True,
                subagents_locked=False,
            ) or ""

        def read(handoff: Handoff, raw: str) -> tuple[dict, str]:
            update, event = self.ops.read(self.call, handoff, raw)
            self.check_edge(
                handoff.state, event,
                with_turn_update(handoff.data, update),
            )
            return update, event

        roles = {role_of(self.flow, s) for s in self.flow.states}
        return Dispatch(
            self.flow, dict.fromkeys(roles, messenger),
            render=render,
            read=read,
            workdir=Path.cwd(), store=store,
            output_schemas=self.ops.output_schemas,
        )

    def check_edge(
        self, state: str, event: str, data: Mapping[str, object]
    ) -> None:
        """Das Ereignis der Antwort hat in ``state`` eine Kante, und
        deren Eingaben liegen vor; ob ein Wächter sie zulässt, prüft die
        Kantenwahl der Bibliothek (:meth:`_refused`)."""
        candidates = self.flow.candidates(state, event)
        if not candidates:
            raise AnswerError(
                f"Antwort in {state}: Ereignis {event} hat keine Kante"
            )
        for transition in candidates:
            missing_input(
                f"{state} --{event}-->", transition.inputs, data
            )
        self.answered = (state, event)


def _output(
    rendering: Rendering,
    messenger: Messenger,
    result: Mapping[str, object],
) -> Output:
    """Die ausgegebene Übergabe; endet der Lauf ohne Übergabe, die
    Nachricht der letzten Kante (z. B. nach PASS). Exit 1, wenn die
    Übergabe einen Befund trägt."""
    state = str(result["state"])
    path = cast(list[Transition], result["path"])
    if result["status"] in {"paused_interactive", "start_failed"}:
        data = cast(Mapping[str, object], result["data"])
        detail = data.get("escalation_detail")
        text = f"Halt: {result['reason']}\n"
        if detail:
            text += f"{detail}\n"
        return Output(text, 1, state)
    if messenger.handed is not None:
        text = messenger.handed.prompt
    else:
        # Endzustand ist das Ziel der letzten Kante: nach dem Ende
        # zeigt die Konfiguration der Lauf-Maschine in der Region
        # ``ablauf`` wieder deren Anfangszustand (beobachtet, getestet
        # in tests/test_package_projection.py, Ende des Ablaufs).
        state = path[-1].target if path else state
        data = cast(Mapping[str, object], result["data"])
        guards = cast(frozenset[str], result["guards"])
        text = rendering.text(
            state, data, path, guards=guards, relay=True,
            subagents_locked=False,
        ) or (
            f"Ende: {state} (keine weitere Übergabe)\n"
        )
    subject = rendering.subject
    code = 0 if subject is None or subject.finding is None else 1
    return Output(text, code, state)
