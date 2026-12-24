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

import json
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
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
from ki_dev.flow.model import Flow
from ki_dev.flow.roles import role_of
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner.beads import BeadsMount
from ki_dev.runner.beads_base import BeadsBase
from ki_dev.runner.call_ledger import CallLedger
from ki_dev.runner.call_schema import call_schema, starts_fresh
from ki_dev.runner.call_sessions import (
    CallSessions,
    note_answer,
    placement,
    quota_session,
    starts_renewal,
)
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
from ki_dev.runner.role_worktree import empty_process, worktree_access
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
        quota = quota_session(
            self.store, role, executor, call, role in handoff.renewals
        )
        return self.meter.measure(role, call, quota)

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
            renewed = starts_renewal(executor, self._placement(handoff))
            schema, own_schema_note = self._schema(handoff, executor)
            prompt = self._prompt(
                replace(handoff, renewed=renewed), own_schema_note
            )
            self.store.write_turn_handoff(
                handoff.operation,
                role_of(self.flow, handoff.state), prompt,
            )
            if self.beads_base is not None:
                self.beads_base.turn_started(self.flow, handoff)
            request = TurnPrompt(
                handoff.attempt, prompt, self.workdir, self.env,
                output_schema=schema,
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
        role = role_of(self.flow, handoff.state)
        note_answer(self.store, role, executor)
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

    def _schema(
        self, handoff: Handoff, executor: TurnExecutor
    ) -> tuple[Mapping[str, object] | None, str]:
        """Verschicktes Schema und der Absatz mit dem eigenen des
        Zustands, falls ein gemeinsames davon abweicht (sonst leer)."""
        cached = (
            isinstance(executor, AgentSession)
            and executor.answer_schema_cached
        )
        sent = call_schema(
            self.flow, self.output_schemas, handoff.state,
            join_fields=cached,
        )
        own = self.output_schemas.get(handoff.state)
        if not cached or sent == own:
            return sent, ""
        text = json.dumps(
            own, ensure_ascii=False, separators=(",", ":")
        )
        return sent, (
            f"Für diese Antwort gilt nur dieses Schema:\n{text}\n"
        )

    def _prompt(self, handoff: Handoff, own_schema_note: str) -> str:
        prompt = self.render(handoff)
        if own_schema_note:
            prompt = f"{prompt.rstrip()}\n\n{own_schema_note}"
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
        if worktree_access(self.flow, handoff.state) == "none":
            return empty_process(self.process, self.store.run_dir,
                                 str(handoff.operation))
        readonly = self._access(handoff) == Access.READ
        process = replace(self.process, worktree_readonly=readonly)
        if self.beads is not None:
            process = self.beads.process(
                process, self.flow, handoff.state
            )
        return process

    def _access(self, handoff: Handoff) -> Access | None:
        role = role_of(self.flow, handoff.state)
        if role is None:
            return self.access
        declared = self.flow.roles[role]["worktree"]
        if self.access == Access.READ or declared == "none":
            return Access.READ
        worktree = Access(declared)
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
        if not isinstance(executor, AgentSession):
            return executor
        place = self._placement(handoff)
        if place is None:
            return executor
        kind, key = place
        sessions = CallSessions(
            self.store, str(role), executor.spec.name, kind
        )
        return sessions.session(executor, key)

    def _placement(self, handoff: Handoff) -> tuple[str, str] | None:
        """Sitzung neben der Rollensitzung, auch für Wiederholungen."""
        role = role_of(self.flow, handoff.state)
        fresh = starts_fresh(self.flow, handoff.state)
        return placement(
            handoff.renewals.get(str(role)), handoff.operation, fresh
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
