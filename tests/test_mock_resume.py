"""Mock-Antworten und Aufrufgrenzen über einen Neustart hinweg."""

import json

import pytest

from ki_dev.adapter.executors import ExecutorSpec, Measure
from ki_dev.adapter.mock import MockAnswers
from ki_dev.run_store import RunStore
from ki_dev.runner.meter import Meter
from tests.test_flow_package_own_ops import (
    ANSWERS,
    TASKS,
    handoffs,
    invoke,
    package,  # noqa: F401
    start,
    write_profile,
)


def test_mock_measures_calls_without_tokens_or_costs(tmp_path):
    spec = ExecutorSpec("mock", "mock", frozenset({Measure.CALLS}))
    mock = MockAnswers(spec, [])
    meter = Meter(RunStore(tmp_path, "m"), {"review": mock}, lambda: 7)
    assert meter.measure("review") == {
        "role": "review", "measured_at": 7, "calls": 0, "gaps": [],
    }


@pytest.mark.parametrize("limit", [1, 2])
@pytest.mark.usefixtures("package")
def test_resume_continues_with_next_answer(
    tmp_path, capsys, limit,
):
    profile = write_profile(tmp_path, ANSWERS)
    profile.write_text(
        profile.read_text(encoding="utf-8")
        + f"\n[limits]\nmax_agent_calls = {limit}\n",
        encoding="utf-8",
    )
    result, store = start(capsys, tmp_path, profile, "fortsetzen")
    assert result["status"] == "stopped"
    assert store.load_record()["data"]["values"] == list(
        range(1, limit + 1)
    )

    profile.write_text(
        profile.read_text(encoding="utf-8").replace(
            f"max_agent_calls = {limit}", "max_agent_calls = 4"
        ), encoding="utf-8",
    )
    out, _ = invoke(
        capsys, "-f", "zaehlen", "resume", "fortsetzen",
        "--runs-dir", str(tmp_path / "runs"), "--profile", str(profile),
    )
    assert json.loads(out)["status"] == "finished"
    assert store.load_record()["data"]["values"] == [1, 2, 3]
    texts = handoffs(store)
    assert len(texts) == 3
    assert all(
        task in text for task, text in zip(TASKS, texts, strict=True)
    )
