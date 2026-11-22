"""Laufzeit des Implementierungsablaufs."""

from __future__ import annotations

from dataclasses import asdict, dataclass

from ki_dev.adapter.contract import Reviewer, RunTask, Worker
from ki_dev.flow_ops.implement.machine import (
    IMPLEMENT,
    Limits,
    MachineState,
    Phase,
    RunState,
    encode_run_state,
)
from ki_dev.flow_ops.implement.ops import ImplementationOperations
from ki_dev.flow_ops.implement.record import RunData
from ki_dev.flow_ops.implement.run_machine import RunMachine
from ki_dev.flow_ops.implement.runtime_data import (
    EvidenceCollector,
    RunResult,
    RunResumeError,
    StaticEvidenceCollector,
    _encode_task,
    read_run_status,
)
from ki_dev.flow_ops.implement.runtime_decisions import Decisions
from ki_dev.flow_ops.implement.runtime_drive import Drive
from ki_dev.flow_ops.implement.runtime_effects import Effects
from ki_dev.flow_ops.implement.runtime_guards import Guards
from ki_dev.flow_ops.implement.runtime_resume import Resume
from ki_dev.ops.git.finalizer import Finalizer
from ki_dev.review_context import (
    DEFAULT_PROJECTION_LIMITS,
    ProjectionLimits,
)
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner.bound import BoundOperations
from ki_dev.runner.call_ledger import CallLedger
from ki_dev.runner.quota_baseline import QuotaBaseline
from ki_dev.runner.safety import SafetyLimits


@dataclass
class RunRuntime(Resume, Drive, Guards, Effects, Decisions):
    """Fährt genau einen Lauf als einziger Schreiber seines
    Datensatzes."""

    store: RunStore
    worker: Worker
    reviewer: Reviewer
    evidence_collector: EvidenceCollector
    finalizer: Finalizer
    limits: ProjectionLimits = DEFAULT_PROJECTION_LIMITS
    safety_limits: SafetyLimits = SafetyLimits()

    def __post_init__(self) -> None:
        sessions = (
            getattr(self.worker, "session_id", None),
            getattr(self.reviewer, "session_id", None),
        )
        if None not in sessions and sessions[0] == sessions[1]:
            raise ValueError(
                "Bau und Review brauchen unabhaengige Sitzungen"
            )
        self._operations = BoundOperations(
            IMPLEMENT.bindings,
            ImplementationOperations(
                self.worker,
                self.reviewer,
                self.evidence_collector,
                self.finalizer,
                self.limits,
            ).catalog(),
        )
        self._ledger = CallLedger(self.store)
        self._quota_baseline = QuotaBaseline(self.store)
        try:
            self._writer = self.store.acquire_writer()
        except RunStoreError as exc:
            raise RunResumeError(str(exc)) from exc
        self._lauf = RunMachine()
        self._data: RunData | None = None

    def close(self) -> None:
        self._writer.close()

    def __enter__(self) -> RunRuntime:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def start(
        self,
        task: RunTask,
        limits: Limits,
        *,
        manifest_extra: dict[str, object] | None = None,
    ) -> RunResult:
        if not isinstance(limits, Limits):
            raise TypeError("limits muss ein machine.Limits-Wert sein")
        manifest = {
            "schema_version": 1,
            "task": _encode_task(task),
            "limits": asdict(limits),
            "safety_limits": asdict(self.safety_limits),
        }
        if manifest_extra:
            overlap = set(manifest) & set(manifest_extra)
            if overlap:
                raise ValueError(
                    f"reservierte Manifestfelder: {sorted(overlap)}"
                )
            manifest.update(manifest_extra)
        if self.store.load_record() is not None:
            runs = self.store.root
            raise RunResumeError(
                f"Lauf {task.run_id} existiert bereits. Stand: "
                f"ki-dev -f implement status {task.run_id} "
                f"--runs-dir {runs}; fortsetzen: ki-dev -f implement "
                f"resume {task.run_id} --runs-dir {runs}; neu "
                "beginnen: anderes --run-id"
            )
        self.store.initialize(manifest)
        self._lauf = RunMachine(limits=limits)
        self._data = {
            "run_state": encode_run_state(
                RunState(
                    task.run_id,
                    0,
                    MachineState(Phase(IMPLEMENT.start)),
                    limits,
                )
            ),
            "task": _encode_task(task),
            "round_id": 1,
            "review_sequence": 0,
            "open_objection": None,
            "round_base": None,
            "run_base": None,
            "work_report": None,
            "evidence": None,
            "reviewed_refs": None,
            "frozen_result": None,
            "final_result": None,
            "decision": None,
            "decisions": [],
            "protocol_error": None,
            "last_error": None,
            "logged": 0,
        }
        self._drive()
        return self.result()



__all__ = [
    "RunRuntime", "RunResult", "RunResumeError",
    "StaticEvidenceCollector", "read_run_status",
]
