"""Optionale Grenzen direkter Modellnutzer vor dem ersten Lauf."""

import pytest

from ki_dev.adapter.mock import MockAnswers
from ki_dev.flow.binding import BindingError
from ki_dev.flow_ops.review.model import FLOW_LIMITS
from ki_dev.runner.limits import RUN_DEFAULTS
from tests.executor_specs import LOCAL
from tests.test_runner_dispatch import Inbox, _answer, _runner


@pytest.mark.parametrize(
    "given", [None, {}, {"flow": {}}, {"run": {"max_agent_calls": 2}}]
)
def test_incomplete_limits_use_model_defaults(tmp_path, given):
    run = _runner(tmp_path, {"worker": Inbox()})
    result = run.start({}, limits=given)
    assert result["status"] == "awaiting_input"
    saved = run.store.load_record()["limits"]
    assert saved["flow"] == FLOW_LIMITS
    assert saved["run"] == {
        **RUN_DEFAULTS, "max_agent_calls": 6,
        **(given or {}).get("run", {}),
    }
    resumed = _runner(tmp_path, {
        "worker": MockAnswers(LOCAL, [_answer("done")]),
        "review": MockAnswers(LOCAL, [_answer("PASS")]),
    })
    assert resumed.resume()["status"] == "finished"
    assert resumed.store.load_record()["limits"] == saved


def test_partial_flow_limits_override_only_one_default(tmp_path):
    run = _runner(tmp_path, {"worker": Inbox()})
    run.start({}, limits={"flow": {"worker_attempts": 2}})
    assert run.store.load_record()["limits"]["flow"] == {
        **FLOW_LIMITS, "worker_attempts": 2
    }


def test_invalid_model_limit_names_path_before_writing(tmp_path):
    run = _runner(tmp_path, {"worker": Inbox()})
    with pytest.raises(
        BindingError, match=r"^limits\.flow\.worker_attempts:"
    ):
        run.start({}, limits={"flow": {"worker_attempts": 0}})
    assert not run.store.run_dir.exists()
