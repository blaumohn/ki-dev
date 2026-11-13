"""Finalisierung als Muster: PASS, Maschinenkanten und Fehlerwege."""

from dataclasses import replace

import pytest

from ki_dev.flow.model import parse_flow, read_raw
from ki_dev.flow.review_flow import ReviewFlow
from ki_dev.flow_ops.review.answers import ReviewOps
from ki_dev.flow_ops.review.model import ReviewModel
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.git import catalog
from ki_dev.ops.git.finalizer import StaticFinalizer
from ki_dev.ops.git.support import FinalizationFailure
from ki_dev.run_store import RunStore
from ki_dev.runner.bound import BoundOperations
from ki_dev.runner.events import check_conformance
from ki_dev.runner.package import PackageRunner
from ki_dev.runner.protocol import RUN_DOC
from ki_dev.step.package import Call
from ki_dev.step.projection import Messenger, Rendering, _output


def finalize_raw():
    raw = read_raw("implement_review")
    raw["pattern_catalog"].append("ki_dev:finalize")
    raw["phase"][0]["use"] = "write_review_preflight_finalize"
    for name, inputs, output, event in [
        ("freeze", ["task", "run_base", "reviewed_refs"],
         "frozen", "frozen"),
        ("finalize_history", ["frozen"], "final", "history_finalized"),
        ("verify", ["frozen", "final"], "verification", None),
        ("integrate", ["frozen", "final"], "integration", None),
    ]:
        binding = {
            "do": f"git.{name}", "input": inputs, "output": output,
        }
        if event:
            binding["success"] = event
        else:
            binding["events"] = (
                ["final_ok", "final_mismatch"] if name == "verify"
                else ["integrated", "integration_failed"]
            )
        raw["op"][name] = binding
    return raw


def make_runner(tmp_path, finalizer=None, *, manual=False):
    flow = parse_flow(finalize_raw())
    specs = catalog(finalizer or StaticFinalizer())
    # The review entry point already carries the preflight facts.
    specs["checks.preflight"] = replace(
        specs["git.verify"], execute=lambda *_: {},
    )
    if manual:
        call = Call(None, position="implement.review", answered=True)
        specs = ReviewOps(ReviewFlow(flow)).catalog(call)
    bound = BoundOperations(flow.bindings, specs)
    return PackageRunner(
        flow, bound, RunStore(tmp_path, "finalize"),
        model=ReviewModel,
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
        issue, run.flow, ReviewOps(ReviewFlow(run.flow)), lambda _: (),
    )
    output = _output(rendering, Messenger(), result)
    assert output.state == "implement.freeze"
    hint = "Finalisierung: ki-dev -f implement resume RUN"
    assert hint in output.text
    edge = result["path"][0]
    assert edge.hint == "Finalisierung: ki-dev -f implement resume RUN"
