from __future__ import annotations

import json

import pytest

from ki_dev.adapter.manual import Inbox, ManualRelay
from ki_dev.deltas import (
    ControllerContext,
)
from ki_dev.flow_ops.implement import ops as implement_ops
from ki_dev.flow_ops.implement.machine import IMPLEMENT, Limits, Phase
from ki_dev.flow_ops.implement.runtime import (
    RunResumeError,
    RunRuntime,
    StaticEvidenceCollector,
)
from ki_dev.ops.git.finalizer import StaticFinalizer
from ki_dev.run_store import RunStore
from ki_dev.runner.review_output import AgentProtocolError
from tests.runtime_fakes import (
    SPECS,
    BrokenIntegrationFinalizer,
    CrashAfterIntegrationFinalizer,
    FakeReviewer,
    FakeWorker,
    _context,
    _runtime,
    _task,
)


def test_resume_rechecks_integration_after_crash_without_artifact(
    tmp_path,
):
    finalizer = CrashAfterIntegrationFinalizer()
    with (
        RunRuntime(
            RunStore(tmp_path, "run-effect-resume"),
            FakeWorker(),
            FakeReviewer(["PASS"]),
            StaticEvidenceCollector((_context(1),)),
            finalizer,
        ) as runtime,
        pytest.raises(SystemExit),
    ):
        runtime.start(_task("run-effect-resume"), Limits())

    with RunRuntime(
        RunStore(tmp_path, "run-effect-resume"),
        FakeWorker(),
        FakeReviewer([]),
        StaticEvidenceCollector((_context(1),)),
        finalizer,
    ) as resumed:
        result = resumed.resume()

    assert result.status == "passed"
    assert finalizer.calls == 2
    assert finalizer.effect_count == 1



def test_failed_operation_sends_its_declared_failure_event(tmp_path):
    """Das Scheitern einer Operation ist das Ereignis, das sie im
    Ablauf nennt (`failure`): bei der Integration finalization_error."""
    with RunRuntime(
        RunStore(tmp_path, "run-broken-integration"),
        FakeWorker(),
        FakeReviewer(["PASS"]),
        StaticEvidenceCollector((_context(1),)),
        BrokenIntegrationFinalizer(),
    ) as runtime:
        result = runtime.start(
            _task("run-broken-integration"), Limits()
        )

    assert result.status == "error"
    assert result.phase is Phase.ERROR
    events = [
        event
        for event in RunStore(
            tmp_path, "run-broken-integration"
        ).load_events()
        if event["region"] == "ablauf"
    ]
    assert events[-1]["event"] == "finalization_error"
    assert events[-1]["state"] == "fast_forward_integrate"



def test_failed_integration_pauses_and_writes_handoff(tmp_path):
    """ucq (wiedereroeffnet): eine fachlich fehlgeschlagene Integration
    (nicht nur ein Prozessabsturz) muss ebenfalls eine
    Sitzungsuebergabe schreiben, nicht nur pausieren."""
    finalizer = StaticFinalizer(fail_integrate=True)
    with RunRuntime(
        RunStore(tmp_path, "run-integrate-fail"),
        FakeWorker(),
        FakeReviewer(["PASS"]),
        StaticEvidenceCollector((_context(1),)),
        finalizer,
    ) as runtime:
        result = runtime.start(_task("run-integrate-fail"), Limits())

    assert result.status == "paused_interactive"
    assert "integration_failed" in result.detail
    handoffs = list(
        (tmp_path / "run-integrate-fail" / "handoff").glob("*.json")
    )
    assert len(handoffs) == 1
    assert (
        json.loads(handoffs[0].read_text())["needed_decision"]
        == "fake integrate"
    )



def test_manual_relay_halts_executor_not_flow_and_continues(tmp_path):
    """Adapter manual: fehlt die Antwort des Boten, hält der Ausführer
    im selben Ablaufzustand an; nach abgelegter Antwort fährt dieselbe
    Operation weiter. Der Bote verbraucht kein Agentenbudget."""
    inbox = tmp_path / "inbox"
    reviewer = FakeReviewer(["PASS"])
    with _runtime(
        tmp_path,
        "run-relay",
        ManualRelay(Inbox(inbox), "worker", SPECS["inbox"]),
        reviewer,
        [_context(1)],
    ) as runtime:
        halted = runtime.start(_task("run-relay"), Limits())
        assert halted.status == "awaiting_input"
        assert halted.phase is Phase.WORKER_STEP
        (ask,) = inbox.glob("*.input.md")
        assert "Bauauftrag fuer Lauf run-relay" in ask.read_text()
        assert not (tmp_path / "run-relay" / "calls").exists()

        again = runtime.resume()
        assert again.status == "awaiting_input"
        assert len(list(inbox.glob("*.input.md"))) == 1

        answer = ask.with_name(
            ask.name.replace(".input.md", ".answer.md")
        )
        answer.write_text("Gebaut und geprüft.")
        with pytest.raises(
            RunResumeError, match="Laufstatus awaiting_input"
        ):
            runtime.resume("Text statt Datei")
        result = runtime.resume()

    assert result.status == "passed"
    assert reviewer.calls == 1



def test_evidence_of_a_foreign_task_is_a_protocol_error():
    wrong = _context(1)
    with pytest.raises(AgentProtocolError, match="fremdem Auftrag"):
        implement_ops._validate_context(
            ControllerContext(
                "Fremder Auftrag", wrong.step_delta, wrong.round_status
            ),
            _task("run-x"),
            1,
        )



def test_record_is_the_only_run_state(tmp_path):
    """Kein Checkpoint neben dem Datensatz: Lauf-Maschine, offene
    Operation und Ablaufzustand stehen in ``record.json``; der
    Ablaufzustand genau einmal (Laufdaten), nicht auch in der
    Konfiguration der Lauf-Maschine."""
    with _runtime(
        tmp_path,
        "run-record",
        FakeWorker(),
        FakeReviewer(["decision"]),
        [_context(1)],
    ) as runtime:
        waiting = runtime.start(_task("run-record"), Limits())

    record = json.loads(
        (tmp_path / "run-record" / "record.json").read_text()
    )
    assert waiting.status == "waiting_decision"
    assert sorted(record["run"]["state"]) == [
        "halt", "idle", "lauf", "operation", "waiting",
    ]
    assert record["pending"] is None
    assert record["data"]["run_state"]["state"]["phase"] == (
        "waiting_decision"
    )
    assert not list((tmp_path / "run-record").glob("*.sqlite*"))



def test_answer_after_process_end_continues_in_a_new_runtime(tmp_path):
    """Halt beendet den Prozess; ein neuer Aufruf liest den Datensatz
    und setzt mit der Antwort fort."""
    reviewer = FakeReviewer(["decision", "PASS"])
    with _runtime(
        tmp_path, "run-answer", FakeWorker(), reviewer, [_context(1)]
    ) as runtime:
        runtime.start(_task("run-answer"), Limits())

    with _runtime(
        tmp_path, "run-answer", FakeWorker(), reviewer, [_context(1)]
    ) as resumed:
        with pytest.raises(
            RunResumeError, match="wartet auf eine Entscheidung"
        ):
            resumed.resume()
        result = resumed.resume("Ablage A")

    assert result.status == "passed"



def test_relay_answer_after_process_end_continues_in_a_new_runtime(
    tmp_path,
):
    """Bote (inbox): Halt in awaiting_input, Prozessende, Antwortdatei,
    neuer Aufruf fährt dieselbe Operation weiter."""
    inbox = tmp_path / "inbox"
    relay = ManualRelay(Inbox(inbox), "worker", SPECS["inbox"])
    reviewer = FakeReviewer(["PASS"])
    with _runtime(
        tmp_path, "run-relay-new", relay, reviewer, [_context(1)]
    ) as runtime:
        halted = runtime.start(_task("run-relay-new"), Limits())
    (ask,) = inbox.glob("*.input.md")
    answer = ask.with_name(ask.name.replace(".input.md", ".answer.md"))
    answer.write_text("Gebaut.")

    with _runtime(
        tmp_path, "run-relay-new", relay, reviewer, [_context(1)]
    ) as resumed:
        result = resumed.resume()

    assert halted.status == "awaiting_input"
    assert result.status == "passed"



def test_a_second_writer_is_rejected(tmp_path):
    with _runtime(
        tmp_path, "run-lock", FakeWorker(), FakeReviewer([]), []
    ), pytest.raises(RunResumeError, match="bereits"):
        _runtime(
            tmp_path, "run-lock", FakeWorker(), FakeReviewer([]), []
        )



def test_langgraph_checkpoint_gets_a_clear_message(tmp_path):
    run_dir = tmp_path / "run-old"
    run_dir.mkdir()
    (run_dir / "checkpoints.sqlite").write_bytes(b"")
    with _runtime(
        tmp_path, "run-old", FakeWorker(), FakeReviewer([]), []
    ) as runtime, pytest.raises(RunResumeError, match="LangGraph"):
        runtime.resume()



def test_manual_review_waits_for_a_new_answer_after_protocol_error(
    tmp_path,
):
    """Eine ungültige Antwort des Boten verbraucht genau einen
    Protokollversuch; der nächste Versuch wartet auf eine neue Datei,
    statt die abgewiesene erneut zu lesen."""
    inbox = tmp_path / "inbox"
    with _runtime(
        tmp_path,
        "run-relay-review",
        FakeWorker(),
        ManualRelay(Inbox(inbox), "review", SPECS["inbox"]),
        [_context(1)],
    ) as runtime:
        halted = runtime.start(_task("run-relay-review"), Limits())
        assert halted.status == "awaiting_input"
        (first,) = inbox.glob("*.input.md")
        first.with_name(
            first.name.replace(".input.md", ".answer.md")
        ).write_text("kein JSON")
        again = runtime.resume()

    assert again.status == "awaiting_input"
    assert again.phase is Phase.CONTROLLER_STEP
    asks = sorted(inbox.glob("*.input.md"))
    assert len(asks) == 2
    assert first in asks



def test_retry_after_protocol_error_names_the_violation(tmp_path):
    """Die Wiederholung erhält den Vertragsfehler der abgewiesenen
    Antwort; derselbe Prompt ergäbe dieselbe Antwort (echter Lauf:
    viermal ``requirement_ref`` bei ``decision``)."""
    inbox = tmp_path / "inbox"
    line = "Vertragsfehler deiner vorigen Antwort: "
    answers = dict.fromkeys(
        IMPLEMENT.review_questions, "nichts gefunden"
    )
    with _runtime(
        tmp_path,
        "run-relay-retry",
        FakeWorker(),
        ManualRelay(Inbox(inbox), "review", SPECS["inbox"]),
        [_context(1)],
    ) as runtime:
        runtime.start(_task("run-relay-retry"), Limits())
        (first,) = inbox.glob("*.input.md")
        first.with_name(
            first.name.replace(".input.md", ".answer.md")
        ).write_text(
            '{"run_id": "run-relay-retry", "round_id": 1, '
            '"event": "decision", "detail": "Test widerspricht", '
            '"requirement_ref": "AC1", '
            f'"answers": {json.dumps(answers)}, '
            '"observations": []}'
        )
        runtime.resume()

    (second,) = set(inbox.glob("*.input.md")) - {first}
    assert f"{line}keiner\n" in first.read_text()
    violation = (
        "requirement_ref: ist außer bei CHANGES-Ereignissen null"
    )
    assert f"{line}{violation}\n" in second.read_text()



