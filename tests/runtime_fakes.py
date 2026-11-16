from __future__ import annotations

import json
from pathlib import Path

from ki_dev.adapter.contract import (
    RunTask,
    WorkReport,
)
from ki_dev.adapter.registry import executor_specs
from ki_dev.deltas import (
    BeadsDelta,
    ChangeMedium,
    CombinedDelta,
    ControllerContext,
    DeltaScope,
    GitDelta,
    GitFileChange,
    RefBoundary,
    RoundStatus,
    VcsRef,
)
from ki_dev.flow_ops.implement.machine import IMPLEMENT
from ki_dev.flow_ops.implement.runtime import (
    RunRuntime,
    StaticEvidenceCollector,
)
from ki_dev.ops.git.finalizer import StaticFinalizer
from ki_dev.run_store import RunStore
from tests.executor_specs import LOCAL

SPECS = executor_specs()



class FakeWorker:
    spec = LOCAL

    def __init__(self, *, crash: bool = False) -> None:
        self.calls = 0
        self.crash = crash

    def work(self, request):
        self.calls += 1
        if self.crash:
            raise SystemExit("simulierter Prozessabbruch")
        return WorkReport(f"Bau {request.round_id}")



class FakeReviewer:
    spec = LOCAL

    def __init__(self, actions) -> None:
        self.actions = list(actions)
        self.calls = 0

    def review(self, request):
        item = self.actions[self.calls]
        self.calls += 1
        if isinstance(item, Exception):
            raise item
        if item not in IMPLEMENT.review_events() and isinstance(
            item, str
        ):
            return item  # Rohtext, z. B. Protokollfehler
        action, ref = (
            item if isinstance(item, tuple) else (item, "AC1")
        )
        detail = (
            ""
            if action == "PASS"
            else f"{action} detail"
        )
        return json.dumps(
            {
                "run_id": request.task.run_id,
                "round_id": request.round_id,
                "event": action,
                "detail": detail,
                "requirement_ref": ref
                if action == "fix"
                else None,
                "answers": dict.fromkeys(
                    IMPLEMENT.review_questions, "nichts gefunden"
                ),
                "observations": [],
            }
        )



class CountingFinalizer(StaticFinalizer):
    def __init__(self) -> None:
        super().__init__()
        self.integrate_calls = 0

    def integrate(self, frozen, final):
        self.integrate_calls += 1
        return super().integrate(frozen, final)



class CrashAfterIntegrationFinalizer(StaticFinalizer):
    def __init__(self) -> None:
        super().__init__()
        self.effect_count = 0
        self.calls = 0

    def integrate(self, frozen, final):
        self.calls += 1
        if self.effect_count == 0:
            self.effect_count = 1
            raise SystemExit("Abbruch nach Integrationswirkung")
        return super().integrate(frozen, final)



def _context(round_id: int) -> ControllerContext:
    git_base = VcsRef(ChangeMedium.GIT, f"g{round_id}-a")
    git_result = VcsRef(ChangeMedium.GIT, f"g{round_id}-b")
    beads = VcsRef(ChangeMedium.BEADS, f"b{round_id}")
    return ControllerContext(
        "Auftrag",
        CombinedDelta(
            DeltaScope.STEP,
            GitDelta(
                RefBoundary(git_base, git_result),
                (GitFileChange("M", "app.py"),),
                "+result = 1",
            ),
            BeadsDelta(RefBoundary(beads, beads), (), ""),
        ),
        RoundStatus(round_id, 5),
    )



def _task(run_id: str) -> RunTask:
    return RunTask(
        run_id,
        "Auftrag",
        ("bd:jbr.2",),
        Path("/work"),
        "write",
        acceptance_criteria=("Kriterium 1",),
    )



def _runtime(tmp_path, run_id, worker, reviewer, contexts):
    return RunRuntime(
        RunStore(tmp_path, run_id),
        worker,
        reviewer,
        StaticEvidenceCollector(tuple(contexts)),
        StaticFinalizer(),
    )



class BrokenIntegrationFinalizer(StaticFinalizer):
    def integrate(self, *_):
        raise RuntimeError("Git kaputt")
