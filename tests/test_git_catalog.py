"""Git-Katalog über den Bindungsvertrag beliebiger Abläufe."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from ki_dev.flow.binding import Binding, OperationFailure
from ki_dev.flow.model import load_flow
from ki_dev.flow.review_flow import ReviewFlow
from ki_dev.flow_ops.review.answers import ReviewOps
from ki_dev.handoff.package import Call
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.git import catalog
from ki_dev.ops.git.finalizer import StaticFinalizer
from ki_dev.runner.bound import BoundOperations


@pytest.mark.parametrize("scope", [None, ["x-1", "x-2"]])
def test_freeze_binding_preserves_artifact_and_event(scope):
    class CapturingFinalizer(StaticFinalizer):
        def freeze(self, **kwargs):
            self.inputs = kwargs
            return {"frozen": kwargs["reviewed_refs"]}

    finalizer = CapturingFinalizer()
    bound = BoundOperations(
        {
            "freeze": Binding(
                "git.freeze",
                ("task", "run_base", "reviewed_refs"),
                "frozen",
                success="frozen",
            )
        },
        catalog(finalizer),
    )
    task = SimpleNamespace(
        workdir=Path("/source"), run_id="run-1", beads_read_set=scope,
    )
    refs = {"git": {"value": "abc123"}}
    artifact = bound.execute(
        "freeze", {"task": task, "run_base": "abc000",
                   "reviewed_refs": refs},
    )
    assert artifact == {"frozen": refs}
    assert bound.accept("freeze", artifact) == (
        {"frozen": artifact}, "frozen"
    )
    assert finalizer.inputs == {
        "source": task.workdir, "run_id": task.run_id,
        "base_refs": "abc000", "reviewed_refs": refs,
        "beads_read_set": scope,
    }


@pytest.mark.parametrize(
    ("operation", "flag", "events"),
    [
        ("verify", "fail_verify", ("final_ok", "final_mismatch")),
        ("integrate", "fail_integrate",
         ("integrated", "integration_failed")),
    ],
)
@pytest.mark.parametrize("failed", [False, True])
def test_result_events(operation, flag, events, failed):
    bound = BoundOperations(
        {"finish": Binding(
            f"git.{operation}", ("frozen", "final"),
            "result", events=events,
        )},
        catalog(StaticFinalizer(**{flag: failed})),
    )
    artifact = bound.execute("finish", {"frozen": {}, "final": {}})
    update, event = bound.accept("finish", artifact)
    assert event == events[int(failed)]
    assert update["result"]["ok"] is not failed


def test_failure_is_an_operation_failure():
    operation = catalog(StaticFinalizer(failure="kein Profil"))[
        "git.freeze"
    ]
    with pytest.raises(OperationFailure, match="kein Profil"):
        operation.execute(
            SimpleNamespace(workdir=Path.cwd(), run_id="run"), {}, {}
        )


@pytest.mark.parametrize("with_profile", [False, True])
def test_review_catalog_injects_only_bound_git_operations(with_profile):
    from dataclasses import replace

    binding = Binding(
        "git.freeze", ("task", "run_base", "reviewed_refs"),
        "frozen", success="frozen",
    )
    flow = replace(load_flow("implement"),
                   bindings={"freeze": binding})
    finalizer = StaticFinalizer() if with_profile else None
    ops = ReviewOps(ReviewFlow(flow))
    specs = ops.catalog(Call(BeadInput(), finalizer=finalizer))
    assert set(specs) & set(catalog(StaticFinalizer())) == {
        "git.freeze"
    }
    bound = BoundOperations(flow.bindings, specs)
    data = {
        "task": SimpleNamespace(workdir=Path.cwd(), run_id="run-1"),
        "run_base": {}, "reviewed_refs": {},
    }
    if with_profile:
        assert bound.execute("freeze", data)["run_id"] == "run-1"
    else:
        with pytest.raises(
            OperationFailure, match="Finalisierung nur mit -f implement"
        ):
            bound.execute("freeze", data)
