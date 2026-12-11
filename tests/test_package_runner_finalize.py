"""Finalisierung als Muster: PASS, Maschinenkanten und Fehlerwege."""

from dataclasses import replace

import pytest

from ki_dev.flow.model import parse_flow, read_raw
from ki_dev.flow.review_flow import ReviewFlow
from ki_dev.flow_ops.review.answers import ReviewOps
from ki_dev.flow_ops.review.model import FinalizationModel
from ki_dev.handoff.package import Call
from ki_dev.handoff.projection import Messenger, _output
from ki_dev.handoff.rendering import Rendering
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.git import catalog
from ki_dev.ops.git.finalizer import StaticFinalizer
from ki_dev.ops.git.support import FinalizationFailure
from ki_dev.run_store import RunStore
from ki_dev.runner.bound import BoundOperations
from ki_dev.runner.events import check_conformance
from ki_dev.runner.history import status_document
from ki_dev.runner.package import PackageRunner
from ki_dev.runner.protocol import RUN_DOC
from ki_dev.runner.session_handoff import held_guards
from tests.source_helpers import verbatim_sources


def make_runner(tmp_path, finalizer=None, *, manual=False):
    flow = parse_flow(read_raw("implement"))
    specs = catalog(finalizer or StaticFinalizer())
    # The review entry point already carries the preflight facts.
    specs["checks.preflight"] = replace(
        specs["git.verify"], execute=lambda *_: {},
    )
    specs["checks.final"] = specs["checks.preflight"]
    if manual:
        call = Call(None, position="implement.review", answered=True)
        specs = ReviewOps(ReviewFlow(flow)).catalog(call)
    bound = BoundOperations(flow.bindings, specs)
    return PackageRunner(
        flow, bound, RunStore(tmp_path, "finalize"),
        model=FinalizationModel,
        turns=lambda _: {
            "event": "PASS",
            "update": {"verdict": {
                "event": "PASS", "detail": "", "requirement_ref": None,
            }},
        },
    )


def data():
    return {
        "facts": ["full_checks"], "run_base": {},
        "reviewed_refs": {},
        "task": {"workdir": "/source", "run_id": "finalize"},
    }


def test_pass_runs_four_machine_steps(tmp_path):
    run = make_runner(tmp_path)
    result = run.start(data(), "implement.review")
    assert result["status"] == "finished"
    assert result["state"] == "finished"
    assert result["path"][-1].target == "finished"
    assert [edge.event for edge in result["path"]] == [
        "PASS", "frozen", "history_finalized", "final_ok", "integrated",
    ]
    rows = [
        row for row in run.store.load_events()
        if row["region"] == "ablauf" and row["event"] != "PASS"
    ]
    assert len(rows) == 4
    assert {row["adapter"] for row in rows} == {"ki-dev"}
    assert check_conformance(
        run.flow, run.store.load_events(), RUN_DOC
    ) == []


@pytest.mark.parametrize(
    ("flag", "event", "reason"),
    [
        ("fail_verify", "final_mismatch", "final_verification_failed"),
        ("fail_integrate", "integration_failed", "integration_failed"),
    ],
)
def test_finalization_result_escalates(tmp_path, flag, event, reason):
    run = make_runner(tmp_path, StaticFinalizer(**{flag: True}))
    result = run.start(data(), "implement.review")
    assert result["status"] == "paused_interactive"
    assert result["reason"] == f"escalation.{reason}"
    assert result["path"][-1].event == event


@pytest.mark.parametrize(
    "operation", ["freeze", "finalize_history", "verify", "integrate"]
)
def test_finalization_failure_reaches_error(tmp_path, operation):
    run = make_runner(tmp_path)

    def fail(*_args, **_kwargs):
        raise FinalizationFailure("technischer Fehler")

    name = f"git.{operation}"
    run.operations.catalog[name] = replace(
        run.operations.catalog[name], execute=fail,
    )
    result = run.start(data(), "implement.review")
    assert result["status"] == "finished"
    assert result["state"] == "error"
    assert result["path"][-1].target == "error"
    assert result["path"][-1].event == "finalization_error"
    assert run.store.load_record()["data"].get("integration") is None


def test_step_stops_before_freeze_without_git_inputs(tmp_path):
    run = make_runner(tmp_path, manual=True)
    result = run.start(
        {"facts": ["full_checks"], "run_base": {}},
        "implement.review",
    )
    assert result["status"] == "awaiting_input"
    assert result["state"] == "implement.freeze"
    assert [edge.event for edge in result["path"]] == ["PASS"]
    issue = BeadInput(id="x-1", title="Titel", description="D")
    rendering = Rendering(
        lambda: issue, run.flow, ReviewOps(ReviewFlow(run.flow)),
        lambda _turn, _issue: (),
        resolve_sources=verbatim_sources,
    )
    # Wie Package.run: die Wächter am Laufmodell zum Ergebnis.
    guards = held_guards(run.flow, run.model)
    output = _output(
        rendering, Messenger(), {**result, "guards": guards}
    )
    assert output.state == "implement.freeze"
    hint = "Finalisierung läuft mit `ki-dev -f implement resume RUN`"
    assert hint in output.text
    edge = result["path"][0]
    assert edge.hint == hint


@pytest.mark.parametrize(
    ("start", "facts", "name", "events"),
    [
        (
            "implement.review", ["checks_deferred"], "checks.final",
            ["checks_passed", "frozen"],
        ),
        (
            "implement.preflight", [], "checks.preflight",
            ["checks_passed", "PASS", "frozen"],
        ),
    ],
)
def test_aborted_check_operation_runs_again(
    tmp_path, start, facts, name, events,
):
    run = make_runner(tmp_path)
    calls = []

    def checks(_run_base):
        calls.append(name)
        if len(calls) == 1:
            raise KeyboardInterrupt()
        return {
            "event": "checks_passed", "run_base": {},
            "reviewed_refs": {}, "facts": ["full_checks"],
            "report": None, "finding": None,
        }

    run.operations.catalog[name] = replace(
        run.operations.catalog[name], execute=checks,
        input_schema={"type": "array"},
        output_schema={"type": "object"}, normalize=None,
    )
    with pytest.raises(KeyboardInterrupt):
        run.start({**data(), "facts": facts}, start)
    assert status_document(run.store)["status"] == "aborted"

    resumed = PackageRunner(
        run.flow, run.operations, run.store,
        model=FinalizationModel, turns=run.turns,
    )
    result = resumed.resume()

    assert calls == [name, name]
    assert result["status"] == "finished"
    assert result["state"] == "finished"
    ran = [
        row["event"] for row in run.store.load_events()
        if row["region"] == "ablauf"
    ]
    assert ran[ran.index("checks_passed"):][:len(events)] == events
