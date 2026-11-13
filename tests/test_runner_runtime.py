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
from ki_dev.flow_ops.implement.machine import IMPLEMENT, Limits, Phase
from ki_dev.flow_ops.implement.runtime import (
    RunRuntime,
    StaticEvidenceCollector,
)
from ki_dev.ops.git.finalizer import StaticFinalizer
from ki_dev.run_store import RunStore
from tests.executor_specs import LOCAL
from tests.turn_helpers import REVIEW_FINDINGS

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



class FailingBuilder(FakeWorker):
    def work(self, request):
        del request
        self.calls += 1
        raise RuntimeError("Prozessfehler")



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
                **REVIEW_FINDINGS,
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



def test_fake_e2e_changes_then_pass_reaches_passed(
    tmp_path,
):
    worker = FakeWorker()
    reviewer = FakeReviewer(["fix", "PASS"])
    with _runtime(
        tmp_path,
        "run-e2e",
        worker,
        reviewer,
        [_context(1), _context(2)],
    ) as runtime:
        result = runtime.start(_task("run-e2e"), Limits())

    assert result.status == "passed"
    assert result.phase is Phase.PASSED
    assert result.round_id == 2
    assert worker.calls == reviewer.calls == 2
    artifacts = list((tmp_path / "run-e2e" / "artifacts").iterdir())
    assert len(artifacts) == 10
    assert (
        len(
            [
                path
                for path in artifacts
                if path.name.startswith("final-")
            ]
        )
        == 4
    )



def test_needs_decision_is_bound_and_resumes_same_run(tmp_path):
    worker = FakeWorker()
    reviewer = FakeReviewer(
        ["decision", "PASS"]
    )
    with _runtime(
        tmp_path, "run-decision", worker, reviewer, [_context(1)]
    ) as runtime:
        waiting = runtime.start(_task("run-decision"), Limits())

    assert waiting.status == "waiting_decision"
    assert worker.calls == 1
    handoffs = list(
        (tmp_path / "run-decision" / "handoff").glob("*.json")
    )
    assert len(handoffs) == 1
    assert (
        json.loads(handoffs[0].read_text())["needed_decision"]
        == "decision detail"
    )

    with _runtime(
        tmp_path, "run-decision", worker, reviewer, [_context(1)]
    ) as resumed:
        result = resumed.resume("Die API bleibt kompatibel.")

    assert result.run_id == "run-decision"
    assert result.status == "passed"
    assert worker.calls == 1
    assert reviewer.calls == 2



def test_escalation_resume_rechecks_and_never_passes_by_itself(
    tmp_path,
):
    worker = FakeWorker()
    reviewer = FakeReviewer(
        ["escalate", "fix"]
    )
    with _runtime(
        tmp_path,
        "run-escalate",
        worker,
        reviewer,
        [_context(1), _context(2)],
    ) as runtime:
        paused = runtime.start(_task("run-escalate"), Limits())
    assert paused.status == "paused_interactive"
    # Die Pause hält den Lauf, nicht den Ablauf: er steht noch dort,
    # wo eskaliert wurde, und setzt dort fort.
    assert paused.phase is Phase.CONTROLLER_STEP
    assert paused.detail == "escalate detail"
    # ucq: der normale Reviewer-ESCALATE-Pfad (nicht nur der
    # Maschinen-Guard) schreibt ebenfalls eine Sitzungsuebergabe.
    handoffs = list(
        (tmp_path / "run-escalate" / "handoff").glob("*.json")
    )
    assert len(handoffs) == 1
    assert (
        json.loads(handoffs[0].read_text())["needed_decision"]
        == "escalate detail"
    )

    with _runtime(
        tmp_path,
        "run-escalate",
        worker,
        reviewer,
        [_context(1), _context(2)],
    ) as resumed:
        result = resumed.resume("Dokumentation wurde ergaenzt.")

    assert result.status != "passed"
    assert result.round_id == 2
    assert reviewer.calls == 2
    assert worker.calls == 2



def test_protocol_attempts_are_bounded(tmp_path):
    invalid = "kein JSON"
    reviewer = FakeReviewer([invalid, invalid])
    with _runtime(
        tmp_path, "run-protocol", FakeWorker(), reviewer, [_context(1)]
    ) as runtime:
        result = runtime.start(
            _task("run-protocol"), Limits(protocol_attempts=1)
        )

    assert result.status == "paused_interactive"
    assert reviewer.calls == 2
    assert "protocol_attempts_exhausted" in result.detail
    handoffs = list(
        (tmp_path / "run-protocol" / "handoff").glob("*.json")
    )
    assert len(handoffs) == 1



def test_process_retries_are_bounded(tmp_path):
    worker = FailingBuilder()
    with _runtime(
        tmp_path,
        "run-process",
        worker,
        FakeReviewer(["PASS"]),
        [_context(1)],
    ) as runtime:
        result = runtime.start(
            _task("run-process"), Limits(process_retries=1)
        )

    assert result.status == "paused_interactive"
    assert worker.calls == 2
    assert "process_retries_exhausted" in result.detail
    handoffs = list(
        (tmp_path / "run-process" / "handoff").glob("*.json")
    )
    assert len(handoffs) == 1



def test_empty_correction_with_run_result_goes_to_review(tmp_path):
    """Regression eigenprobe-641 (ki-dev-ablauf-hm76): nach ``fix``
    ändert der Worker nichts, weil der Stand schon passt. Statt
    desselben Bauauftrags prüft das Review den Stand erneut."""
    unchanged = VcsRef(ChangeMedium.GIT, "g1-b")
    beads = VcsRef(ChangeMedium.BEADS, "b1")
    round_one = _context(1)
    empty_round_two = ControllerContext(
        "Auftrag",
        CombinedDelta(
            DeltaScope.STEP,
            GitDelta(RefBoundary(unchanged, unchanged), (), ""),
            BeadsDelta(RefBoundary(beads, beads), (), ""),
        ),
        RoundStatus(2, 5),
        run_delta=CombinedDelta(
            DeltaScope.RUN,
            round_one.step_delta.git,
            round_one.step_delta.beads,
        ),
    )
    worker = FakeWorker()
    reviewer = FakeReviewer(["fix", "PASS"])
    with _runtime(
        tmp_path,
        "run-empty-fix",
        worker,
        reviewer,
        [round_one, empty_round_two],
    ) as runtime:
        result = runtime.start(_task("run-empty-fix"), Limits())

    assert result.status == "passed"
    assert worker.calls == 2
    assert reviewer.calls == 2



