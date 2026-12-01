"""Übergaben an Executoren: wer eine Übergabe bearbeitet.

Die Rolle steht am Zustand des Ablaufs (``role`` der Übergabe), welcher
Executor sie bearbeitet, sagt das Profil (Rolle → Executor; eine
Übergabe ohne Rolle, etwa eine Entscheidung des Menschen, unter
``None``). Den Text der Übergabe und die Deutung der Antwort steckt
der Aufrufer ein; der Ausführer kennt weder Rollen- noch Phasennamen.
Fehlt die Antwort noch (Bote), hält der Lauf
(:class:`~ki_dev.runner.protocol.AwaitingAnswer`).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path

from ki_dev.adapter.agent import AgentSession
from ki_dev.adapter.contract import (
    AgentTurnError,
    AnswerPending,
    QuotaExhausted,
    TurnExecutor,
    TurnPrompt,
)
from ki_dev.adapter.executors.container import ContainerProcess
from ki_dev.adapter.executors.contract import (
    Access,
    Measure,
    TurnResult,
    TurnStatus,
)
from ki_dev.adapter.manual import ManualRelay
from ki_dev.flow.model import Flow
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner.beads import BeadsMount
from ki_dev.runner.beads_base import BeadsBase
from ki_dev.runner.call_ledger import CallLedger
from ki_dev.runner.call_sessions import CallSessions
from ki_dev.runner.handoff import Handoff
from ki_dev.runner.meter import Meter
from ki_dev.runner.protocol import (
    AgentFailed,
    AwaitingAnswer,
    ProcessError,
    ProtocolError,
    QuotaHalt,
    TurnFailed,
)
from ki_dev.runner.worktree_base import WorktreeBase
from ki_dev.usage import UsageStatus
from ki_dev.usage_accounting import UsageAttribution, UsagePurpose

Render = Callable[[Handoff], str]
"""Text der Übergabe (Vorlage und Bausteine)."""

Read = Callable[[Handoff, str], tuple[dict, str]]
"""Formale Antwort → neue Laufdaten und Ereignis des Ablaufs; ein
Vertragsfehler ist eine Ausnahme des Aufrufers."""


@dataclass(frozen=True)
class Dispatch:
    """Bearbeitet eine Übergabe mit dem Executor ihrer Rolle
    (:data:`~ki_dev.runner.handoff.TurnRun`)."""

    flow: Flow
    executors: Mapping[str | None, TurnExecutor]
    render: Render
    read: Read
    workdir: Path
    store: RunStore
    env: Mapping[str, str] = field(default_factory=dict)
    output_schemas: Mapping[str, Mapping[str, object]] = field(
        default_factory=dict
    )
    access: Access | None = None
    process: ContainerProcess | None = None
    beads: BeadsMount | None = None
    beads_base: BeadsBase | None = None
    """Driftbasis: ein Schreibzug verschiebt sie (Wirkung)."""
    worktree_base: WorktreeBase | None = None
    """Arbeitsbaum-Basis vor dem Start einer Übergabe mit Rolle."""
    meter: Meter | None = None
    ledger: CallLedger | None = None
    """Budgetbilanz der Aufrufe (Wirkung): bucht, was ein Executor mit
    ``Measure.BUDGET`` ausführt."""

    def measure(self, handoff: Handoff) -> dict | None:
        """Messung vor dem Start der Übergabe (Wirkung, keine
        Entscheidung); ``None``: nichts zu messen."""
        if self.meter is None:
            return None
        role = role_of(self.flow, handoff.state)
        executor = self.executors.get(role)
        if executor is None:
            return self.meter.measure(role)
        call = self._executor(handoff)
        return self.meter.measure(
            role, call, self._quota_session(role, executor, call)
        )

    def _quota_session(
        self, role: str, agent: TurnExecutor, call: TurnExecutor
    ) -> TurnExecutor:
        """Das Kontingent gilt kontoweit, sein Messwert liegt aber an
        einer Sitzung, die schon geantwortet hat: bei ``fresh`` die
        zuletzt angelegte der Rolle, sonst die der Rolle."""
        if call is agent or not isinstance(agent, AgentSession):
            return agent
        sessions = CallSessions(self.store, role, agent.spec.name)
        latest = sessions.latest()
        if latest is None:
            return agent
        return replace(agent, session_id=latest)

    def turn_starting(self, handoff: Handoff) -> None:
        """Arbeitsbaum-Basis vor ``start`` (Wirkung); eine Übergabe
        ohne Rolle hat keinen Agentenaufruf und keine Basis."""
        if self.worktree_base is None:
            return
        if role_of(self.flow, handoff.state) is None:
            return
        self.worktree_base.turn_started(handoff)

    def reserve(self, handoff: Handoff) -> str | None:
        """Reservierung der Kennung vor ``start`` (Wirkung, nur
        schreiben); ``None``, wenn der Executor nicht im Budget
        gebucht wird. Erlaubt ist der Aufruf erst, wenn der Wächter
        ``within_limits`` der Lauf-Maschine das sagt."""
        executor = self._executor(handoff)
        if not executor.spec.measures & {Measure.BUDGET, Measure.CALLS}:
            return None
        if self.ledger is None:
            raise RunStoreError(
                f"{handoff.state}: Budget ohne Verbrauchsbilanz"
            )
        call_id = f"{handoff.operation}-{uuid.uuid4().hex}"
        self.ledger.reserve(
            call_id,
            str(handoff.operation),
            Measure.BUDGET in executor.spec.measures,
            executor.spec.transport,
            attribution=self._attribution(handoff, executor),
            group=handoff.data.get("usage_group"),
        )
        return call_id

    def reconcile(self, call_id: str, artifact: object) -> None:
        """Abgleich eines unklaren Aufrufs mit dem Nachweis des
        Menschen."""
        if self.ledger is None:
            raise RunStoreError("Abgleich ohne Verbrauchsbilanz")
        self.ledger.reconcile(call_id, artifact)

    def abandon(self, call_id: str, bound_usd: float | None) -> None:
        """Abgebrochenen Aufruf ohne Änderung verbuchen."""
        if self.ledger is None:
            raise RunStoreError("Abbruch ohne Verbrauchsbilanz")
        self.ledger.abandon(call_id, bound_usd)

    def __call__(self, handoff: Handoff) -> dict[str, object]:
        executor = self._executor(handoff)
        try:
            if handoff.operation is None:
                raise RunStoreError("Übergabe ohne Operationskennung")
            prompt = self._prompt(handoff)
            self.store.write_turn_handoff(
                handoff.operation,
                role_of(self.flow, handoff.state), prompt,
            )
            if self.beads_base is not None:
                self.beads_base.turn_started(self.flow, handoff)
            request = TurnPrompt(
                handoff.attempt, prompt, self.workdir, self.env,
                output_schema=self.output_schemas.get(handoff.state),
                process=self._process(handoff),
                access=self._access(handoff),
            )
        except Exception:
            if self.ledger is not None and handoff.call_id is not None:
                self.ledger.finish(
                    handoff.call_id,
                    TurnResult(
                        TurnStatus.START_ERROR, None, "", "", (), 0.0,
                    ),
                    "Ablage gescheitert, kein Aufruf",
                )
            raise
        try:
            answer = executor.ask(request)
        except AnswerPending as exc:
            self._book(handoff, executor, f"Antwort ausstehend: {exc}")
            raise AwaitingAnswer(str(exc)) from exc
        except QuotaExhausted as exc:
            role = role_of(self.flow, handoff.state)
            reason = _quota_reason(role, exc.result.quota_resets)
            self._book(handoff, executor, reason)
            raise QuotaHalt(reason) from exc
        except AgentTurnError as exc:
            reason = f"{type(exc).__name__}: {exc}"
            self._book(handoff, executor, reason)
            raise AgentFailed(reason) from exc
        except OSError as exc:
            reason = f"{type(exc).__name__}: {exc}"
            self._book(handoff, executor, reason)
            raise ProcessError(reason) from exc
        except Exception as exc:
            if handoff.call_id is None:
                raise
            reason = f"{type(exc).__name__}: {exc}"
            self._book(handoff, executor, reason)
            raise TurnFailed(reason) from exc
        self._book(handoff, executor, None)
        try:
            update, event = self.read(handoff, answer)
        except ValueError as exc:
            reason = f"{type(exc).__name__}: {exc}"
            path = self.store.write_rejected_answer(answer)
            raise ProtocolError(reason, path) from exc
        if self.beads_base is not None:
            update = _with_base(update, self.beads_base.turn_finished(
                self.flow, handoff, handoff.data
            ))
        return {
            "event": event,
            "update": update,
            "adapter": executor.spec.name,
        }

    def _prompt(self, handoff: Handoff) -> str:
        prompt = self.render(handoff)
        if self.flow.state(handoff.state).answer_schema is None:
            return prompt
        # Jede offene Operation beginnt mit "hold"; frühere Turns
        # dürfen ihre Fehlermeldung nicht an diesen Turn weitergeben.
        for row in reversed(self.store.load_events()):
            if row["region"] != "operation":
                continue
            if row["event"] == "hold":
                break
            if row["event"] == "protocol_error":
                return (
                    f"{prompt.rstrip()}\n\n"
                    f"Protokollfehler: {row['reason']}\n"
                )
        return prompt

    def _process(self, handoff: Handoff) -> ContainerProcess | None:
        if self.process is None:
            return None
        process = replace(
            self.process,
            worktree_readonly=self._access(handoff) == Access.READ,
        )
        if self.beads is not None:
            process = self.beads.process(
                process, self.flow, handoff.state
            )
        return process

    def _access(self, handoff: Handoff) -> Access | None:
        role = role_of(self.flow, handoff.state)
        if role is None:
            return self.access
        if self.access == Access.READ:
            return Access.READ
        worktree = Access(self.flow.roles[role]["worktree"])
        if self.access == Access.HOST and worktree == Access.WRITE:
            return Access.HOST
        return worktree

    def _executor(self, handoff: Handoff) -> TurnExecutor:
        role = role_of(self.flow, handoff.state)
        executor = self.executors.get(role)
        if executor is None:
            raise RunStoreError(
                f"{handoff.state}: kein Executor für die Rolle {role}"
            )
        # Nur Agentensitzungen haben eine Kennung; Bote und Mock
        # bleiben auch bei ``fresh``, wie sie sind.
        if isinstance(executor, AgentSession) and self._fresh(handoff):
            return self._fresh_session(handoff, executor)
        return executor

    def _fresh(self, handoff: Handoff) -> bool:
        return any(
            op.turn is not None and op.session == "fresh"
            for op in self.flow.state(handoff.state).operations
        )

    def _fresh_session(
        self, handoff: Handoff, agent: AgentSession
    ) -> AgentSession:
        """Sitzung dieser Operation (auch für ihre Wiederholungen);
        die ``session_id`` der Rolle gilt hier nicht."""
        operation = handoff.operation
        if operation is None:
            raise RunStoreError("Übergabe ohne Operationskennung")
        sessions = CallSessions(
            self.store, str(role_of(self.flow, handoff.state)),
            agent.spec.name,
        )
        return agent.for_call(
            sessions.load(operation), partial(sessions.save, operation)
        )

    def _book(
        self,
        handoff: Handoff,
        executor: TurnExecutor,
        error: str | None,
    ) -> None:
        """Verbrauch zuerst buchen, dann die Reservierung abschließen;
        sonst bliebe sie auch nach einem Fehler ungeklärt."""
        if self.ledger is None or handoff.call_id is None:
            return
        result = getattr(executor, "last_result", None)
        event = result.usage_event if result is not None else None
        if event is not None and event.status in (
            UsageStatus.MEASURED,
            UsageStatus.PARTIAL,
        ):
            self.ledger.record_usage(
                handoff.call_id,
                event,
                f"turn:{handoff.call_id}",
                summary=True,
            )
        self.ledger.finish(handoff.call_id, result, error)

    def _attribution(
        self, handoff: Handoff, executor: TurnExecutor
    ) -> UsageAttribution:
        """Zurechnung zum Auftrag aus ``usage_task`` der Laufdaten."""
        role = role_of(self.flow, handoff.state) or handoff.state
        binding = handoff.data.get("usage_task")
        if not isinstance(binding, Mapping):
            binding = {}
        if self.flow.state(handoff.state).purpose == "repair":
            purpose = UsagePurpose.REPAIR
        else:
            purpose = UsagePurpose(
                self.flow.roles.get(role, {}).get(
                    "purpose", "implementation"
                )
            )
        return UsageAttribution(
            bead_id=binding.get("bead_id"),
            task_revision=binding.get("task_revision"),
            family_id=binding.get("family_id"),
            family_revision=binding.get("family_revision"),
            parent_bead_id=binding.get("parent_bead_id"),
            role=role,
            purpose=purpose,
            session_id=getattr(executor, "session_id", None),
        )


def _with_base(update: dict, base: dict) -> dict:
    """Neue Driftbasis einsetzen; ein ``task`` der Antwort behält
    seine Schlüssel und erhält nur die neue Lesemenge."""
    if "task" in update and "task" in base:
        task = {**update["task"],
                "beads_read_set": base["task"]["beads_read_set"]}
        return {**update, **base, "task": task}
    return {**update, **base}


def _quota_reason(role: str | None, resets: str | None) -> str:
    return (
        f"Kontingentreserve erschöpft für {role}: Kontolimit des "
        f"Executors erreicht; Zurücksetzung {resets or 'unbekannt'}"
    )


def role_of(flow: Flow, state: str) -> str | None:
    """Rolle der Übergabe in ``state`` (``None``: keine Rolle, etwa
    eine Entscheidung des Menschen)."""
    for operation in flow.state(state).operations:
        if operation.turn is not None:
            return operation.role
    return None


def relayed(
    executors: Mapping[str | None, TurnExecutor], flow: Flow, state: str
) -> bool:
    """Ein Bote (``ManualRelay``, Adapter manual) überbringt die
    Übergabe in ``state``. Ohne Rolle (Entscheidung des Menschen) ist
    der Mensch der Bote; eine Rolle ohne Executor ist ein Fehler."""
    role = role_of(flow, state)
    if role is not None and role not in executors:
        raise RunStoreError(
            f"{state}: kein Executor für die Rolle {role}"
        )
    return role is None or isinstance(executors[role], ManualRelay)
