"""Claude-Ergebnisstrom: Zerlegung und Verbrauch über alle
``result``-Ereignisse."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from ki_dev.adapter.executors import (
    ClaudeCliAdapter,
    Effort,
    TurnRequest,
    TurnResult,
    TurnStatus,
)
from ki_dev.adapter.executors.claude_usage import (
    _claude_usage,
    claude_stream,
)
from ki_dev.adapter.executors.contract import TurnBudget
from ki_dev.adapter.executors.metering import claude_result
from ki_dev.adapter.executors.quota_contract import QuotaStatus

from .conftest import FakeRunner
from .usage_fakes import (
    claude_rate_limit_event,
    claude_result_event,
    three_rounds,
)

FIXTURES = Path(__file__).parent.parent / "golden" / "executors"
SESSION = "b3f1c0de-0000-4000-8000-000000000002"
NOW = 1_000.0


def _result(stdout, **kwargs):
    return replace(
        TurnResult(TurnStatus.OK, 0, stdout, "", (), 1.0), **kwargs
    )


def _claude(**kwargs):
    return json.dumps(claude_result_event(**kwargs))


def _result_event(
    index: int, answer: str, tokens: int, turns: int, **over
) -> dict:
    usage = {
        "input_tokens": tokens,
        "output_tokens": tokens + 1,
        "cache_read_input_tokens": tokens + 2,
        "cache_creation_input_tokens": tokens + 3,
    }
    fields = {
        "result": answer,
        "num_turns": turns,
        "total_cost_usd": 0.5,
        "session_id": SESSION,
        "usage": usage,
        **over,
    }
    return claude_result_event(index, **fields)


def _lines(*events: dict | str) -> str:
    return "\n".join(
        event if isinstance(event, str) else json.dumps(event)
        for event in events
    )


FIRST = _result_event(0, "erste", 100, 7)
LAST = _result_event(1, "letzte", 10, 2)


def _two_rounds() -> str:
    return _lines(
        claude_rate_limit_event(0.5, resets_at=5_000),
        FIRST,
        "{unlesbar",
        claude_rate_limit_event(0.25, resets_at=5_000),
        LAST,
    )


def _claude_turn(stdout: str) -> TurnResult:
    return claude_result(_result(stdout), claude_stream(stdout))


def test_stream_keeps_all_results_and_the_last_line_and_quota():
    stream = claude_stream(_two_rounds())
    assert stream.results == (FIRST, LAST)
    assert stream.result_line == json.dumps(LAST)
    assert stream.quota == (pytest.approx(25.0), 5_000)


def test_stream_without_result_event_keeps_stdout():
    stdout = _lines({"type": "system"}, "[1]", "{unlesbar")
    stream = claude_stream(stdout)
    assert stream.result_line == stdout
    assert stream.quota is None
    assert stream.results == ()


def test_usage_is_the_sum_of_all_result_events():
    result = _claude_turn(_two_rounds())
    assert result.ok
    assert result.usage == {
        "input_tokens": 110,
        "output_tokens": 112,
        "cache_read_input_tokens": 114,
        "cache_creation_input_tokens": 116,
        "num_turns": 9,
        "cost_usd": 0.5,
    }


def test_three_rounds_sum_all_models_and_keep_the_last_cost():
    stdout = _lines(*three_rounds("letzte"))
    result = _claude_turn(stdout)
    assert result.ok
    assert result.stdout == "letzte"
    assert result.usage == {
        "input_tokens": 224406,
        "output_tokens": 65738,
        "cache_read_input_tokens": 2965317,
        "cache_creation_input_tokens": 143985,
        "num_turns": 6,
        "cost_usd": 0.75,
    }
    tokens = result.usage_event.tokens
    assert (tokens.fresh_input, tokens.output) == (224406, 65738)


def test_earlier_error_does_not_fail_a_successful_last_event():
    first = {**FIRST, "is_error": True, "subtype": "error_max_turns"}
    result = _claude_turn(_lines(first, LAST))
    assert result.ok
    assert result.stdout == "letzte"
    assert result.usage["num_turns"] == 9


def test_new_session_id_comes_from_the_last_result_event():
    earlier = "b3f1c0de-0000-4000-8000-000000000001"
    first = {**FIRST, "session_id": earlier}
    runner = FakeRunner(_result(_lines(first, LAST)))
    request = replace(_request(), session_id=None)
    result = ClaudeCliAdapter(runner=runner).send_turn(request)
    assert result.ok
    assert result.session_id == SESSION


def test_empty_model_usage_counts_zero():
    result = _claude_turn(_claude(model_usage_since_last_result={}))
    assert result.ok
    assert result.usage["input_tokens"] == 0
    assert result.usage["output_tokens"] == 0
    assert result.usage["cache_read_input_tokens"] == 0
    assert result.usage["cache_creation_input_tokens"] == 0


def _without_model_usage(**last) -> str:
    """Drei Ereignisse, im mittleren fehlt das Feld."""
    middle = _result_event(1, "mitte", 5, 1)
    del middle["model_usage_since_last_result"]
    final = _result_event(2, "letzte", 10, 2, **last)
    return _lines(FIRST, middle, final)


def test_missing_model_usage_in_one_event_is_a_stop():
    result = _claude_turn(_without_model_usage())
    assert result.status is TurnStatus.NONZERO_EXIT
    assert result.usage is None
    assert result.usage_event is None
    assert result.error == (
        "Verbrauchsnachweis fehlt/ungueltig: "
        "results[1].model_usage_since_last_result fehlt/ungueltig"
    )


def test_failed_turn_without_model_usage_keeps_the_cli_message():
    result = _claude_turn(_without_model_usage(is_error=True))
    assert result.status is TurnStatus.NONZERO_EXIT
    assert result.usage is None
    assert result.usage_event is None
    assert result.error == "letzte"


@pytest.mark.parametrize("value", [-987, True, 1.0])
def test_invalid_counter_in_an_earlier_event_names_its_path(value):
    counters = dict.fromkeys(
        (
            "inputTokens",
            "outputTokens",
            "cacheReadInputTokens",
            "cacheCreationInputTokens",
        ),
        3,
    )
    broken = _result_event(
        1,
        "mitte",
        5,
        1,
        model_usage_since_last_result={
            "claude-opus": {**counters, "inputTokens": value}
        },
    )
    later = _result_event(2, "letzte", 10, 2)
    result = _claude_turn(_lines(FIRST, broken, later))
    assert result.status is TurnStatus.NONZERO_EXIT
    assert result.usage is None
    assert result.error == (
        "Verbrauchsnachweis fehlt/ungueltig: results[1]."
        "model_usage_since_last_result.claude-opus.inputTokens "
        "fehlt/ungueltig"
    )


def test_the_first_invalid_event_in_stream_order_is_named():
    result = _claude_turn(
        _lines({**FIRST, "num_turns": -1}, {**LAST, "num_turns": -1})
    )
    assert "results[0].num_turns" in result.error


@pytest.mark.parametrize(
    ("changes", "path"),
    [
        (
            {"model_usage_since_last_result": {"m": {}}},
            "model_usage_since_last_result.m.",
        ),
        ({"num_turns": 1.0}, "num_turns"),
        ({"total_cost_usd": float("inf")}, "total_cost_usd"),
        ({"total_cost_usd": -0.5}, "total_cost_usd"),
    ],
)
def test_invalid_field_in_an_earlier_event_is_a_stop(changes, path):
    result = _claude_turn(_lines({**FIRST, **changes}, LAST))
    assert result.usage is None
    assert f"results[0].{path}" in result.error


@pytest.mark.parametrize(
    ("name", "tokens"),
    [
        ("claude-new-structured", (2, 405, 0, 11173)),
        ("claude-resume-structured", (2, 240, 11173, 912)),
    ],
)
def test_golden_usage_is_unchanged(name, tokens):
    result = _claude_turn((FIXTURES / f"{name}.jsonl").read_text())
    assert result.ok
    keys = (
        "input_tokens",
        "output_tokens",
        "cache_read_input_tokens",
        "cache_creation_input_tokens",
    )
    assert tuple(result.usage[key] for key in keys) == tokens
    assert result.usage["num_turns"] == 2


def _request():
    return TurnRequest(
        "session",
        "auftrag",
        "model",
        Effort.MEDIUM,
        Path("/work"),
        budget=TurnBudget(),
    )


def test_real_adapter_takes_answer_and_quota_from_stream(tmp_path):
    adapter = ClaudeCliAdapter(
        runner=FakeRunner(_result(_two_rounds())),
        quota_dir=tmp_path,
        environ={},
        clock=lambda: NOW,
    )
    result = adapter.send_turn(_request())
    assert result.ok
    assert result.stdout == "letzte"
    quota = adapter.measure_quota(_request().session_id)
    assert quota.status is QuotaStatus.MEASURED
    assert quota.used_percent == pytest.approx(25.0)
    assert quota.resets_at == 5_000


def test_claude_stream_turn_stores_five_hour_quota():
    stdout = _lines(
        {"type": "system"}, claude_rate_limit_event(), _claude()
    )
    adapter = ClaudeCliAdapter(runner=FakeRunner(_result(stdout)))
    result = adapter.send_turn(_request())
    assert result.ok
    assert result.stdout == "fertig"
    measurement = adapter.measure_quota(_request().session_id)
    assert measurement.status is QuotaStatus.MEASURED
    assert measurement.used_percent == pytest.approx(14.0)
    assert measurement.resets_at == 9_999_999_999


def test_claude_turn_without_rate_limit_event_keeps_last_value():
    """Abbruch oder Fehler ohne Ereignis darf den Messwert nicht
    verlieren und nichts dauerhaft blockieren."""
    first = _lines(claude_rate_limit_event(), _claude())
    adapter = ClaudeCliAdapter(runner=FakeRunner(_result(first)))
    adapter.send_turn(_request())
    adapter = ClaudeCliAdapter(runner=FakeRunner(_result(_claude())))
    assert adapter.send_turn(_request()).ok
    measurement = adapter.measure_quota(_request().session_id)
    assert measurement.status is QuotaStatus.MEASURED
    assert measurement.used_percent == pytest.approx(14.0)


def test_claude_first_turn_without_event_stays_pending():
    adapter = ClaudeCliAdapter(runner=FakeRunner(_result(_claude())))
    assert adapter.send_turn(_request()).ok
    status = adapter.measure_quota(_request().session_id).status
    assert status is QuotaStatus.PENDING


def test_claude_expired_quota_window_is_pending_again():
    stdout = _lines(claude_rate_limit_event(resets_at=1), _claude())
    adapter = ClaudeCliAdapter(runner=FakeRunner(_result(stdout)))
    adapter.send_turn(_request())
    measurement = adapter.measure_quota(_request().session_id)
    assert measurement.status is QuotaStatus.PENDING


@pytest.mark.parametrize(
    "model_usage", [None, {"m": {"inputTokens": -1}}]
)
def test_invalid_usage_in_last_result_event_is_a_stop(model_usage):
    broken = _result_event(
        1, "letzte", 10, 2, model_usage_since_last_result=model_usage
    )
    result = _claude_turn(_lines(FIRST, broken))
    assert result.status is TurnStatus.NONZERO_EXIT
    assert result.error.startswith("Verbrauchsnachweis fehlt/ungueltig")
    assert result.usage is None


def test_usage_of_no_result_event_is_an_error_not_zero():
    with pytest.raises(ValueError, match="results"):
        _claude_usage(())


def test_stream_without_result_event_fails_without_usage():
    quota = claude_rate_limit_event(0.5, resets_at=5_000)
    result = _claude_turn(_lines({"type": "system"}, quota))
    assert result.status is TurnStatus.NONZERO_EXIT
    assert result.usage is None
