"""Gemeinsamer Helfer für Claude-``result``-Ereignisse."""

from __future__ import annotations

import json

import pytest

from ki_dev.adapter.executors import TurnResult, TurnStatus
from ki_dev.adapter.executors.claude_usage import claude_stream
from ki_dev.adapter.executors.metering import claude_result

from .usage_fakes import claude_result_event

USAGE = {
    "input_tokens": 1,
    "output_tokens": 2,
    "cache_read_input_tokens": 0,
    "cache_creation_input_tokens": 4,
}
DERIVED = {
    "claude-test": {
        "inputTokens": 1,
        "outputTokens": 2,
        "cacheReadInputTokens": 0,
        "cacheCreationInputTokens": 4,
    }
}
DEFAULT = {
    "claude-test": {
        "inputTokens": 10,
        "outputTokens": 20,
        "cacheReadInputTokens": 500,
        "cacheCreationInputTokens": 30,
    }
}


def test_model_usage_follows_the_final_usage():
    event = claude_result_event(usage=USAGE)
    assert event["model_usage_since_last_result"] == DERIVED


@pytest.mark.parametrize(
    "usage",
    [
        None,
        [1, 2, 0, 4],
        {},
        {"input_tokens": 1},
        {**USAGE, "output_tokens": -1},
        {**USAGE, "input_tokens": True},
        {**USAGE, "cache_read_input_tokens": 1.0},
    ],
)
def test_invalid_usage_gets_the_default_counters(usage):
    event = claude_result_event(usage=usage)
    assert event["usage"] == usage
    assert event["model_usage_since_last_result"] == DEFAULT


@pytest.mark.parametrize("explicit", [None, {}, {"anderes": {}}])
def test_explicit_model_usage_is_kept(explicit):
    event = claude_result_event(
        usage=USAGE, model_usage_since_last_result=explicit
    )
    assert event["model_usage_since_last_result"] == explicit


def test_index_becomes_result_index():
    assert claude_result_event()["result_index"] == 0
    assert claude_result_event(2)["result_index"] == 2


def test_event_passes_the_real_stream_and_result():
    event = claude_result_event(usage=USAGE, num_turns=5)
    stdout = json.dumps(event)
    turn = TurnResult(TurnStatus.OK, 0, stdout, "", (), 1.0)
    result = claude_result(turn, claude_stream(stdout))
    assert result.ok
    assert result.usage == {**USAGE, "num_turns": 5, "cost_usd": 0.2}
