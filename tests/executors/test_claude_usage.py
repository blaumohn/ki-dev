"""Claude-Ergebnisstrom: Zerlegung und Verbrauch des letzten
``result``-Ereignisses."""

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
from ki_dev.adapter.executors.claude_usage import claude_stream
from ki_dev.adapter.executors.contract import TurnBudget
from ki_dev.adapter.executors.metering import claude_result
from ki_dev.adapter.executors.quota_contract import QuotaStatus

from .conftest import FakeRunner
from .usage_fakes import claude_rate_limit_event, claude_result_event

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


def test_usage_comes_from_the_last_result_event():
    result = _claude_turn(_two_rounds())
    assert result.ok
    assert result.usage == {
        **LAST["usage"],
        "num_turns": 2,
        "cost_usd": 0.5,
    }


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


@pytest.mark.parametrize("usage", [None, {"input_tokens": -1}])
def test_invalid_usage_in_last_result_event_is_a_stop(usage):
    broken = _result_event(1, "letzte", 10, 2, usage=usage)
    result = _claude_turn(_lines(FIRST, broken))
    assert result.status is TurnStatus.NONZERO_EXIT
    assert result.error.startswith("Verbrauchsnachweis fehlt/ungueltig")
    assert result.usage is None


def test_stream_without_result_event_fails_without_usage():
    quota = claude_rate_limit_event(0.5, resets_at=5_000)
    result = _claude_turn(_lines({"type": "system"}, quota))
    assert result.status is TurnStatus.NONZERO_EXIT
    assert result.usage is None
