from __future__ import annotations

import pytest

from ki_dev.deltas import (
    BeadsDelta,
    ChangeMedium,
    CombinedDelta,
    ControllerContext,
    DeltaScope,
    GitDelta,
    RefBoundary,
    RoundStatus,
    VcsRef,
)
from ki_dev.flow_ops.implement.machine import Limits, Phase
from ki_dev.flow_ops.implement.runtime import (
    RunRuntime,
    StaticEvidenceCollector,
)
from ki_dev.ops.git.finalizer import StaticFinalizer
from ki_dev.run_store import RunStore
from tests.test_runner_runtime import (
    CountingFinalizer,
    FakeReviewer,
    FakeWorker,
    _context,
    _runtime,
    _task,
)


def test_empty_result_feedback_reruns_build_instead_of_reusing_artifact(
    tmp_path,
):
    """Regression: leere Rueckkopplung muss echt neu bauen.

    ``_feed_back_empty_result`` oeffnet einen neuen
    Worker-Zyklus, ohne ``round_id`` (Graph-Zustand) oder
    ``process_retry`` fortzuschreiben -- nur
    ``worker_attempt`` steigt. Bildete ``_operation()`` die
    operation_id weiterhin nur aus round_id/process_retry,
    waere sie identisch mit der des ersten, bereits
    gespeicherten Bauversuchs, und ``_progress_operation``
    haette dessen Artefakt einfach wiederverwendet, statt
    den Builder fuer den tatsaechlich neuen Versuch erneut
    aufzurufen.
    """
    empty_context = ControllerContext(
        "Auftrag",
        CombinedDelta(
            DeltaScope.STEP,
            GitDelta(
                RefBoundary(
                    VcsRef(ChangeMedium.GIT, "g1-a"),
                    VcsRef(ChangeMedium.GIT, "g1-a"),
                ),
                (),
                "",
            ),
            BeadsDelta(
                RefBoundary(
                    VcsRef(ChangeMedium.BEADS, "b1"),
                    VcsRef(ChangeMedium.BEADS, "b1"),
                ),
                (),
                "",
            ),
        ),
        RoundStatus(1, 5),
    )
    worker = FakeWorker()
    reviewer = FakeReviewer(["PASS"])
    with _runtime(
        tmp_path, "run-empty-result", worker, reviewer, [empty_context]
    ) as runtime:
        result = runtime.start(
            _task("run-empty-result"), Limits(changes_rounds=1)
        )

    assert result.status == "paused_interactive"
    assert "empty_result_unresolved" in result.detail
    assert worker.calls == 2



def test_changes_rounds_are_bounded(tmp_path):
    reviewer = FakeReviewer(
        ["fix", "fix"]
    )
    worker = FakeWorker()
    with _runtime(
        tmp_path,
        "run-rounds",
        worker,
        reviewer,
        [_context(1), _context(2)],
    ) as runtime:
        result = runtime.start(
            _task("run-rounds"), Limits(changes_rounds=1)
        )

    assert result.status == "paused_interactive"
    assert worker.calls == reviewer.calls == 2
    assert "changes_rounds_exhausted" in result.detail



def test_crash_after_effect_without_artifact_is_not_repeated(tmp_path):
    worker = FakeWorker(crash=True)
    reviewer = FakeReviewer(["PASS"])
    with (
        _runtime(
            tmp_path, "run-uncertain", worker, reviewer, [_context(1)]
        ) as runtime,
        pytest.raises(SystemExit),
    ):
        runtime.start(_task("run-uncertain"), Limits())
    assert worker.calls == 1

    worker.crash = False
    with _runtime(
        tmp_path, "run-uncertain", worker, reviewer, [_context(1)]
    ) as resumed:
        result = resumed.resume()

    assert result.status == "uncertain"
    assert result.operation_id == "r0001-work-w0001-p0000-t0000-d0000"
    assert worker.calls == 1



def test_uncertain_effect_can_be_reconciled_explicitly(tmp_path):
    worker = FakeWorker(crash=True)
    reviewer = FakeReviewer(["PASS"])
    with (
        _runtime(
            tmp_path, "run-reconcile", worker, reviewer, [_context(1)]
        ) as runtime,
        pytest.raises(SystemExit),
    ):
        runtime.start(_task("run-reconcile"), Limits())

    worker.crash = False
    with _runtime(
        tmp_path, "run-reconcile", worker, reviewer, [_context(1)]
    ) as resumed:
        uncertain = resumed.resume()
        result = resumed.reconcile(
            uncertain.operation_id,
            {
                "summary": "extern abgeglichen",
                "event": "worker_completed",
            },
        )

    assert result.status == "passed"
    assert worker.calls == 1



def test_saved_result_survives_crash_before_graph_checkpoint(
    tmp_path, monkeypatch
):
    worker = FakeWorker()
    reviewer = FakeReviewer(["PASS"])
    original = RunStore.write_artifact
    crashed = False

    def write_then_crash(store, operation_id, value):
        nonlocal crashed
        original(store, operation_id, value)
        if "work-w" in operation_id and not crashed:
            crashed = True
            raise SystemExit("nach Persistenz")

    monkeypatch.setattr(RunStore, "write_artifact", write_then_crash)
    with (
        _runtime(
            tmp_path, "run-saved", worker, reviewer, [_context(1)]
        ) as runtime,
        pytest.raises(SystemExit),
    ):
        runtime.start(_task("run-saved"), Limits())

    monkeypatch.setattr(RunStore, "write_artifact", original)
    with _runtime(
        tmp_path, "run-saved", worker, reviewer, [_context(1)]
    ) as resumed:
        result = resumed.resume()

    assert result.status == "passed"
    assert worker.calls == 1



def test_saved_review_is_not_delivered_again_after_restart(
    tmp_path, monkeypatch
):
    worker = FakeWorker()
    reviewer = FakeReviewer(["PASS"])
    original = RunStore.write_artifact
    crashed = False

    def write_then_crash(store, operation_id, value):
        nonlocal crashed
        original(store, operation_id, value)
        if "-review-" in operation_id and not crashed:
            crashed = True
            raise SystemExit("Review gesichert")

    monkeypatch.setattr(RunStore, "write_artifact", write_then_crash)
    with (
        _runtime(
            tmp_path, "run-review", worker, reviewer, [_context(1)]
        ) as runtime,
        pytest.raises(SystemExit),
    ):
        runtime.start(_task("run-review"), Limits())

    monkeypatch.setattr(RunStore, "write_artifact", original)
    with _runtime(
        tmp_path, "run-review", worker, reviewer, [_context(1)]
    ) as resumed:
        result = resumed.resume()

    assert result.status == "passed"
    assert reviewer.calls == 1
    messages = tmp_path / "run-review" / "messages"
    assert len(list(messages.iterdir())) == 1



def test_saved_integration_is_not_repeated_after_restart(
    tmp_path, monkeypatch
):
    worker = FakeWorker()
    reviewer = FakeReviewer(["PASS"])
    finalizer = CountingFinalizer()
    original = RunStore.write_artifact

    def write_then_crash(store, operation_id, value):
        original(store, operation_id, value)
        if operation_id.startswith("final-integrate"):
            raise SystemExit("Integration gesichert")

    monkeypatch.setattr(RunStore, "write_artifact", write_then_crash)
    with (
        RunRuntime(
            RunStore(tmp_path, "run-final-resume"),
            worker,
            reviewer,
            StaticEvidenceCollector((_context(1),)),
            finalizer,
        ) as runtime,
        pytest.raises(SystemExit),
    ):
        runtime.start(_task("run-final-resume"), Limits())

    monkeypatch.setattr(RunStore, "write_artifact", original)
    with RunRuntime(
        RunStore(tmp_path, "run-final-resume"),
        worker,
        reviewer,
        StaticEvidenceCollector((_context(1),)),
        finalizer,
    ) as resumed:
        result = resumed.resume()

    assert result.status == "passed"
    assert result.phase is Phase.PASSED
    assert finalizer.integrate_calls == 1



def test_failed_final_verification_never_passes_and_can_resume(
    tmp_path,
):
    finalizer = StaticFinalizer(fail_verify=True)
    with RunRuntime(
        RunStore(tmp_path, "run-final-drift"),
        FakeWorker(),
        FakeReviewer(["PASS"]),
        StaticEvidenceCollector((_context(1),)),
        finalizer,
    ) as runtime:
        paused = runtime.start(_task("run-final-drift"), Limits())

    assert paused.status == "paused_interactive"
    assert paused.phase is Phase.VERIFY_FINAL_RESULT
    assert "final_verification_failed" in paused.detail
    # ucq (wiedereroeffnet): auch eine fehlgeschlagene Abschlusspruefung
    # muss eine Sitzungsuebergabe schreiben.
    handoffs = list(
        (tmp_path / "run-final-drift" / "handoff").glob("*.json")
    )
    assert len(handoffs) == 1

    finalizer.fail_verify = False
    with RunRuntime(
        RunStore(tmp_path, "run-final-drift"),
        FakeWorker(),
        FakeReviewer([]),
        StaticEvidenceCollector((_context(1),)),
        finalizer,
    ) as resumed:
        result = resumed.resume("Zieldrift wurde extern behoben.")

    assert result.status == "passed"
    assert result.phase is Phase.PASSED



