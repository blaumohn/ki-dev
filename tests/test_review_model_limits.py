"""Ablaufgrenzen des Review-Pakets: Modell liest sie, auch im Lauf."""

import pytest

from ki_dev.flow.binding import BindingError
from ki_dev.flow.review_flow import ReviewFlow
from ki_dev.flow_ops.review.answers import ReviewOps
from ki_dev.flow_ops.review.model import ReviewModel
from ki_dev.runner.limits import resolve
from tests.package_fixtures import text_flow
from tests.test_package_runner import review_runner


def test_review_model_reads_flow_limits_of_review_ops():
    flow = text_flow()
    ops = ReviewOps(ReviewFlow(flow))
    limits = resolve(
        {}, (), ops.flow_limits, ops.flow_limits_schema, phases=1
    )
    model = ReviewModel(limits=limits)
    assert model.limits["flow"] == {
        "changes_rounds": 5,
        "worker_attempts": 12,
        "max_failed_corrections": 2,
        "max_stagnant_changes": 3,
    }
    with pytest.raises(BindingError, match=r"^limits\.flow\.foo:"):
        resolve(
            {"flow": {"foo": 1}},
            (),
            ops.flow_limits,
            ops.flow_limits_schema,
            phases=1,
        )


def test_review_model_reads_limits_in_a_run(tmp_path):
    def turns(handoff):
        event = (
            "PASS" if handoff.state == "implement.review" else "done"
        )
        return {"event": event, "update": {}}

    run = review_runner(tmp_path, turns)
    run.start({}, limits={"flow": {"changes_rounds": 1}})
    assert isinstance(run.model, ReviewModel)
    assert run.model.limits["flow"]["changes_rounds"] == 1
    assert run.model.limits["flow"]["worker_attempts"] == 12
