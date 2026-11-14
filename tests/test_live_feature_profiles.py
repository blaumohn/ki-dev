"""Offline: gemischte Live-Profile halten die Aufrufgrenze ein."""

import json

import pytest
from jsonschema import validate

from ki_dev.flow.model import load_flow
from ki_dev.flow.review_flow import ReviewFlow
from ki_dev.flow_ops.review.answers import ReviewOps
from ki_dev.flow_ops.review.model import FLOW_LIMITS, FLOW_LIMITS_SCHEMA
from ki_dev.runner.profile import load_profile
from tests.live import support
from tests.live.feature_support import mixed_profile

executor = support.executor
live_paths = support.live_paths
live_profile = support.live_profile


@pytest.mark.parametrize("role", ["worker", "review"])
@pytest.mark.parametrize("events", [
    ("PASS",), ("fix", "PASS"), ("decision",), ("fix",) * 4,
])
def test_mixed_profiles_validate(live_profile, executor, role, events):
    path = mixed_profile(
        live_profile, real_role=role, events=events
    )
    # Mehrmaliges Konfigurieren ersetzt die Rolle vollständig.
    mixed_profile(path, real_role=role, events=events)
    profile = load_profile(path)
    assert profile.limits["run"]["max_agent_calls"] == 3
    assert profile.roles[role]["executor"] == executor
    assert profile.roles[role]["model"] == support.MODELS[executor]
    mock = profile.roles["review" if role == "worker" else "worker"]
    assert mock["executor"] == "mock"
    ops = ReviewOps(ReviewFlow(load_flow("implement")))
    state = "implement.review" if role == "worker" else "implement"
    if role == "worker":
        for answer in mock["answers"]:
            verdict = json.loads(answer)
            validate(verdict, ops.output_schemas[state])
            assert verdict["preflight_args"] == []
            assert verdict["preflight_skip"] == []
            assert set(verdict["answers"]) == set(
                ops.flow.flow.review_questions
            )
    else:
        assert mock["file"] == "MOCK.md"
        assert mock["answers"] == ["{}"] * 3
    validate({**FLOW_LIMITS, "max_failed_corrections": 10,
              "max_stagnant_changes": 10}, FLOW_LIMITS_SCHEMA)
