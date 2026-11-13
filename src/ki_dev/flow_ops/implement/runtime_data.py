"""Laufdaten, Referenzgrenzen und Status des Laufs."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, cast

from ki_dev.adapter.agent import AgentReviewer, AgentWorker
from ki_dev.adapter.contract import (
    BeadsChange,
    Reviewer,
    RunTask,
    Worker,
    WorkReport,
)
from ki_dev.deltas import (
    ControllerContext,
    StepDeltaAssessment,
    assess_step_delta,
)
from ki_dev.flow.model import FlowError
from ki_dev.flow_ops.implement.machine import (
    IMPLEMENT,
    MachineEscalation,
    MachineEscalationCause,
    Phase,
    RunStateFormatError,
    decode_run_state,
)
from ki_dev.flow_ops.implement.record import (
    RunData,
    RunRecordError,
    decode_record,
)
from ki_dev.flow_ops.implement.review_output import ReviewDecision
from ki_dev.flow_ops.implement.run_machine import RunMachine
from ki_dev.fsm import RecordError
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner.safety import SafetyLimits

_log = logging.getLogger("ki_dev.run")

# Operationen aus ``implement.toml``: sofort erzeugte Ereignisse
# (``_step``) und gespeicherte externe Wirkungen
# (``_execute_operation``). Beide Mengen zusammen müssen genau das
# Vokabular des Ablaufs sein.
_IMMEDIATE_OPERATIONS = frozenset(
    {"start", "task", "prepare", "checkpoint"}
)
_EXTERNAL_OPERATIONS = frozenset(IMPLEMENT.bindings)
if (
    set(IMPLEMENT.vocabulary.operations)
    != _IMMEDIATE_OPERATIONS | _EXTERNAL_OPERATIONS
):
    raise FlowError(
        "implement.toml: Operationen passen nicht zur Laufzeit"
    )

# Zustandsarten, deren Erreichen der Lauf-Maschine als Halt gemeldet
# wird (Ereignis = Name des Zustands).
# Agentenoperationen des Umsetzungsablaufs und die Rolle, die sie
# ausführt (Konfigurationsschlüssel, Verbrauchsbuch, Budget).
_AGENT_ROLES = {
    name: b.role
    for name, b in IMPLEMENT.bindings.items()
    if b.role is not None
}
# Datensatz aus der Zeit vor python-statemachine (LangGraph).
_LANGGRAPH_CHECKPOINT = "checkpoints.sqlite"


# Halte des Workers, die nach eigener Änderung durch Test-Tor und Review
# gehen (Fakt ``worker_changed``).
_WORKER_HALTS = frozenset({"worker_escalate", "worker_needs_decision"})


class RunResumeError(RuntimeError):
    """Eine Wiederaufnahme passt nicht zum gespeicherten Lauf."""


class EvidenceCollector(Protocol):
    """Erfasst Grenzen und beobachtete Wirkung eines Baus."""

    def prepare(self, task: RunTask, round_id: int) -> object: ...

    def collect(
        self,
        task: RunTask,
        round_id: int,
        base: object,
        run_base: object,
        report: WorkReport,
    ) -> ControllerContext: ...

    def beads_change(
        self, task: RunTask, refs: object
    ) -> BeadsChange | None: ...

    def changed(
        self, task: RunTask, round_id: int, base: object
    ) -> bool: ...


@dataclass(frozen=True)
class RunResult:
    run_id: str
    status: str
    round_id: int
    phase: Phase
    detail: str | None = None
    operation_id: str | None = None
    observations: tuple[str, ...] = ()
    """Beobachtungen des letzten Reviews, für den Menschen."""




def _review_attempt(state: RunData, pending: dict[str, object]) -> str:
    """Review-Operation plus Protokollversuch: eine Wiederholung nach
    ungültiger Antwort ist ein neuer Versuch."""
    counters = decode_run_state(state["run_state"]).state.counters
    return f"{pending['id']}-t{counters.protocol_attempt:04d}"


def _adapter_name(actor: Worker | Reviewer) -> str:
    return actor.spec.name


def _measured(actor: Worker | Reviewer) -> AgentWorker | AgentReviewer:
    """Rolle mit deklarierter Messung: die Deklaration ist beim Laden
    gegen die Fähigkeiten des Transports geprüft (``registry``)."""
    return cast(AgentWorker | AgentReviewer, actor)


def _origin(role: str, actor: Worker | Reviewer) -> str:
    session = getattr(actor, "session_id", None) or "neu"
    return f"{role} (executor={actor.spec.name}, session={session})"


def _halted_by_guard(update: dict[str, object]) -> bool:
    run = decode_run_state(cast(dict[str, object], update["run_state"]))
    return (
        isinstance(run.escalation, MachineEscalation)
        and run.escalation.cause
        is MachineEscalationCause.EXECUTION_GUARD
    )


def _result(lauf: RunMachine, data: RunData) -> RunResult:
    run = decode_run_state(data["run_state"])
    pending = lauf.pending or {}
    detail = data["last_error"]
    if run.escalation is not None:
        cause = str(run.escalation.cause)
        if detail != cause:
            detail = f"{cause}: {detail}" if detail else cause
    return RunResult(
        run_id=run.run_id,
        status=lauf.status,
        round_id=data["round_id"],
        phase=run.state.phase,
        detail=detail,
        operation_id=cast(str | None, pending.get("id")),
        observations=_observations(data),
    )


def _observations(data: RunData) -> tuple[str, ...]:
    """Reviews ohne das Feld (vor den Prüffragen) haben keine."""
    decision = cast("dict[str, object] | None", data.get("decision"))
    if not decision:
        return ()
    return tuple(cast("list[str]", decision.get("observations", [])))


def read_run_status(store: RunStore) -> RunResult:
    """Lies den zuletzt gespeicherten Laufstatus rein lesend.

    Der Datensatz wird je Schritt atomar ersetzt (``os.replace``); ein
    Leser sieht deshalb immer einen ganzen Stand, nie eine Mischung aus
    zwei Schreibvorgängen. Ein ungültiger Datensatz wird als
    ``RunResumeError`` mit Feldpfad gemeldet."""
    return _result(*_read_record(store))


def _read_record(store: RunStore) -> tuple[RunMachine, RunData]:
    try:
        document = store.load_record()
    except RunStoreError as exc:
        raise RunResumeError(
            f"Lauf {store.run_id} ist unvollstaendig: {exc}"
        ) from exc
    if document is None:
        if (store.run_dir / _LANGGRAPH_CHECKPOINT).exists():
            raise RunResumeError(
                f"Lauf {store.run_id} stammt aus einer älteren "
                "ki-dev-Version (LangGraph-Checkpoint) und ist nicht "
                "fortsetzbar; bitte neu starten"
            )
        raise RunResumeError(f"Lauf {store.run_id} fehlt")
    try:
        return decode_record(document)
    except (RunRecordError, RecordError, RunStateFormatError) as exc:
        raise RunResumeError(
            f"Lauf {store.run_id} ist unvollstaendig: {exc}"
        ) from exc


def _quota_reserve_reason(
    origin: str, measurement: object, limits: SafetyLimits
) -> str | None:
    remaining = 100.0 - measurement.used_percent
    if remaining > limits.min_remaining_percent:
        return None
    return (
        f"Schutzreserve unterschritten fuer {origin}: verbleibend "
        f"{remaining:g}% <= Reserve {limits.min_remaining_percent:g}%"
    )


def _encode_task(task: RunTask) -> dict[str, object]:
    return {
        "run_id": task.run_id,
        "task": task.task,
        "sources": list(task.sources),
        "workdir": str(task.workdir),
        "access_profile": task.access_profile,
        "acceptance_criteria": list(task.acceptance_criteria),
        "env": dict(task.env),
    }


def _task(state: RunData) -> RunTask:
    value = state["task"]
    return RunTask(
        run_id=cast(str, value["run_id"]),
        task=cast(str, value["task"]),
        sources=tuple(cast(list[str], value["sources"])),
        workdir=Path(cast(str, value["workdir"])),
        access_profile=cast(str, value["access_profile"]),
        acceptance_criteria=tuple(
            cast(list[str], value["acceptance_criteria"])
        ),
        env=cast(dict[str, str], value["env"]),
    )


def _decode_decision(value: dict[str, object]) -> ReviewDecision:
    return ReviewDecision(
        cast(str, value["run_id"]),
        cast(int, value["round_id"]),
        cast(str, value["event"]),
        cast(str, value["detail"]),
        cast("str | None", value["requirement_ref"]),
    )


@dataclass(frozen=True)
class StaticEvidenceCollector:
    """Einfacher Collector fuer kontrollierte Einbettungen und Tests."""

    contexts: tuple[ControllerContext, ...]

    def prepare(self, task: RunTask, round_id: int) -> object:
        return {"run_id": task.run_id, "round_id": round_id}

    def beads_change(
        self, task: RunTask, refs: object
    ) -> BeadsChange | None:
        del task, refs
        return None

    def changed(
        self, task: RunTask, round_id: int, base: object
    ) -> bool:
        """Wie der Kontext der Runde: wirksamer Schrittdelta."""
        del task, base
        if round_id > len(self.contexts):
            return False
        step = self.contexts[round_id - 1].step_delta
        return assess_step_delta(step) is StepDeltaAssessment.EFFECTIVE

    def collect(
        self,
        task: RunTask,
        round_id: int,
        base: object,
        run_base: object,
        report: WorkReport,
    ) -> ControllerContext:
        del task, base, run_base, report
        try:
            return self.contexts[round_id - 1]
        except IndexError as exc:
            raise RuntimeError(
                f"kein Kontext fuer Runde {round_id}"
            ) from exc
