"""Verlorene ``result``-Ereignisse fallen an ``result_index`` auf."""

from __future__ import annotations

import json

import pytest

from ki_dev.adapter.executors import TurnResult, TurnStatus
from ki_dev.adapter.executors.claude_usage import claude_stream
from ki_dev.adapter.executors.metering import claude_result

from .usage_fakes import claude_result_event, three_rounds


def _claude_turn(*lines: dict | str) -> TurnResult:
    """Sonst erfolgreicher Prozess; Text steht unverändert im Strom."""
    stdout = "\n".join(
        line if isinstance(line, str) else json.dumps(line)
        for line in lines
    )
    turn = TurnResult(TurnStatus.OK, 0, stdout, "", (), 1.0)
    return claude_result(turn, claude_stream(stdout))


def _without_index(index: int) -> dict:
    event = dict(claude_result_event(index))
    del event["result_index"]
    return event


def _assert_stop_at(result: TurnResult, position: int) -> None:
    assert result.status is TurnStatus.NONZERO_EXIT
    assert result.usage is None
    assert result.usage_event is None
    assert result.error == (
        "Verbrauchsnachweis fehlt/ungueltig: "
        f"results[{position}].result_index fehlt/ungueltig"
    )


# Abgeschnittene ``result``-Zeile der mittleren Runde.
_TRUNCATED = json.dumps(claude_result_event(1))[:40]


@pytest.mark.parametrize(
    ("lines", "position"),
    [
        ((claude_result_event(0), claude_result_event(2)), 1),
        ((claude_result_event(1), claude_result_event(2)), 0),
        (
            (
                claude_result_event(0),
                _TRUNCATED,
                claude_result_event(2),
            ),
            1,
        ),
        (
            (
                claude_result_event(0),
                _without_index(1),
                claude_result_event(2),
            ),
            1,
        ),
        ((claude_result_event(0), claude_result_event(0)), 1),
    ],
    ids=["gap", "starts-at-1", "unreadable", "missing", "duplicate"],
)
def test_broken_numbering_is_a_stop(lines, position):
    _assert_stop_at(_claude_turn(*lines), position)


@pytest.mark.parametrize("value", [-1, True, 1.0, "1", None])
def test_invalid_result_index_is_a_stop(value):
    broken = claude_result_event(1, result_index=value)
    result = _claude_turn(
        claude_result_event(0), broken, claude_result_event(2)
    )
    _assert_stop_at(result, 1)


def test_field_checks_of_all_events_come_before_the_numbering():
    result = _claude_turn(
        claude_result_event(1), claude_result_event(2, num_turns=-1)
    )
    assert "results[1].num_turns" in result.error


def test_failed_turn_with_a_gap_keeps_the_cli_message():
    result = _claude_turn(
        claude_result_event(0),
        claude_result_event(2, is_error=True, result="Meldung der CLI"),
    )
    assert result.status is TurnStatus.NONZERO_EXIT
    assert result.usage is None
    assert result.usage_event is None
    assert result.error == "Meldung der CLI"


def test_gapless_rounds_keep_the_sum():
    result = _claude_turn(*three_rounds("letzte"))
    assert result.ok
    assert result.usage["input_tokens"] == 224406
    assert result.usage["output_tokens"] == 65738
    assert result.usage["num_turns"] == 6
