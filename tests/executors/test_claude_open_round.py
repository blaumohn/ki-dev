"""Abbruch mitten in einer Runde: Der Verbrauch der fertigen Runden
bleibt als Teilwert."""

from __future__ import annotations

import json

import pytest

from ki_dev.adapter.executors import (
    ClaudeCliAdapter,
    TurnResult,
    TurnStatus,
)
from ki_dev.adapter.executors.claude_usage import claude_stream
from ki_dev.adapter.executors.metering import claude_result
from ki_dev.usage import UsageStatus

from .usage_fakes import (
    claude_assistant_event,
    claude_init_event,
    claude_task_notification_event,
    rounds_with_unreadable_last,
    three_rounds,
)

_NOTE = (
    "Verbrauch nur teilweise bekannt: Abbruch nach 3 fertigen Runden"
)
_NOTE_TWO_READABLE = (
    "Verbrauch nur teilweise bekannt: Abbruch nach 2 fertigen Runden"
)


def _stdout(*events: dict | str) -> str:
    """Ein ``str`` steht unverändert als Zeile im Strom."""
    return "\n".join(
        event if isinstance(event, str) else json.dumps(event)
        for event in events
    )


def _claude_turn(*events: dict | str, exit_code: int = 0) -> TurnResult:
    """Mit unterstützter CLI-Version: ``PARTIAL`` folgt dann nur aus
    dem Strom."""
    stdout = _stdout(*events)
    status = TurnStatus.NONZERO_EXIT if exit_code else TurnStatus.OK
    turn = TurnResult(status, exit_code, stdout, "", (), 1.0)
    return claude_result(
        turn,
        claude_stream(stdout),
        cli_version=ClaudeCliAdapter.cli_version_pin,
    )


def _failed_rounds(message: str = "Meldung der CLI") -> list[dict]:
    rounds = three_rounds(message)
    rounds[-1]["is_error"] = True
    return rounds


def _without_index(rounds: list[dict]) -> list[dict]:
    del rounds[1]["result_index"]
    return rounds


@pytest.mark.parametrize(
    ("events", "open_round"),
    [
        ((claude_assistant_event(),), False),
        ((*three_rounds("x"), claude_assistant_event()), True),
        ((*three_rounds("x"), claude_init_event()), True),
        ((*three_rounds("x"), claude_task_notification_event()), False),
        ((claude_init_event(), *three_rounds("x")), False),
    ],
    ids=[
        "no-result",
        "assistant",
        "init-only",
        "task-notification",
        "init-before-first-result",
    ],
)
def test_open_round(events, open_round):
    assert claude_stream(_stdout(*events)).open_round is open_round


@pytest.mark.parametrize("exit_code", [0, 7])
@pytest.mark.parametrize(
    "opening",
    [claude_assistant_event, claude_init_event],
    ids=["assistant", "init-only"],
)
def test_open_round_is_a_failure_with_partial_usage(opening, exit_code):
    result = _claude_turn(
        *three_rounds("frühere Antwort"),
        opening(),
        exit_code=exit_code,
    )
    assert result.status is TurnStatus.NONZERO_EXIT
    assert result.stdout == "frühere Antwort"
    assert result.usage["input_tokens"] == 224406
    assert result.usage["output_tokens"] == 65738
    assert result.usage["num_turns"] == 6
    assert result.usage_event.status is UsageStatus.PARTIAL
    assert result.usage_event.detail == _NOTE
    assert result.error == f"frühere Antwort; {_NOTE}"


def test_long_cli_message_is_cut_but_the_note_stays():
    message = "x" * 2500
    result = _claude_turn(
        *_failed_rounds(message), claude_assistant_event()
    )
    assert result.error == f"{message[:2000]}; {_NOTE}"


def test_task_notification_after_a_failure_stays_measured():
    result = _claude_turn(
        *_failed_rounds(), claude_task_notification_event()
    )
    assert result.status is TurnStatus.NONZERO_EXIT
    assert result.usage_event.status is UsageStatus.MEASURED
    assert result.error == "Meldung der CLI"


def test_task_notification_after_success_stays_ok():
    result = _claude_turn(
        *three_rounds("letzte"), claude_task_notification_event()
    )
    assert result.ok
    assert result.usage_event.status is UsageStatus.MEASURED


def test_invalid_event_in_a_successful_open_round_has_no_proof():
    result = _claude_turn(
        *_without_index(three_rounds("letzte")),
        claude_assistant_event(),
    )
    assert result.status is TurnStatus.NONZERO_EXIT
    assert result.usage is None
    assert result.usage_event is None
    assert result.error == (
        "Verbrauchsnachweis fehlt/ungueltig: "
        "results[1].result_index fehlt/ungueltig"
    )


@pytest.mark.parametrize(
    ("rounds", "exit_code"),
    [(_failed_rounds(), 0), (three_rounds("Meldung der CLI"), 7)],
    ids=["is-error", "exit-code"],
)
def test_invalid_event_in_a_failed_open_round_stays_unknown(
    rounds, exit_code
):
    result = _claude_turn(
        *_without_index(rounds),
        claude_assistant_event(),
        exit_code=exit_code,
    )
    assert result.status is TurnStatus.NONZERO_EXIT
    assert result.usage is None
    assert result.usage_event is None
    assert result.error == "Meldung der CLI"


def test_unreadable_last_result_leaves_its_round_open():
    stream = claude_stream(
        _stdout(*rounds_with_unreadable_last("letzte"))
    )
    assert stream.open_round is True
    assert len(stream.results) == 2


@pytest.mark.parametrize("exit_code", [0, 7])
def test_unreadable_last_result_keeps_the_readable_rounds(exit_code):
    result = _claude_turn(
        *rounds_with_unreadable_last("letzte"), exit_code=exit_code
    )
    assert result.status is TurnStatus.NONZERO_EXIT
    assert result.stdout == "offen"
    assert result.usage == {
        "input_tokens": 224400,
        "output_tokens": 65474,
        "cache_read_input_tokens": 2668161,
        "cache_creation_input_tokens": 143158,
        "num_turns": 3,
        "cost_usd": 0.5,
    }
    assert result.usage_event.status is UsageStatus.PARTIAL
    assert result.usage_event.detail == _NOTE_TWO_READABLE
    assert result.error.endswith(_NOTE_TWO_READABLE)


@pytest.mark.parametrize("exit_code", [0, 7])
def test_unreadable_only_result_has_no_usage(exit_code):
    cut_line = rounds_with_unreadable_last("letzte")[-1]
    events = (claude_init_event(), claude_assistant_event(), cut_line)
    stdout = _stdout(*events)
    assert claude_stream(stdout).open_round is False
    result = _claude_turn(*events, exit_code=exit_code)
    assert result.status is TurnStatus.NONZERO_EXIT
    assert result.usage is None
    assert result.usage_event is None
    # Ohne ``result``-Ereignis gilt der ganze Strom als unlesbare
    # Antwort; nach Fehlschlag steht er selbst im Fehlertext.
    prefix = (
        f"{stdout}; " if exit_code
        else "Verbrauchsnachweis fehlt/ungueltig: "
    )
    assert result.error.startswith(f"{prefix}Extra data: ")
    assert "Verbrauch nur teilweise bekannt" not in result.error


def test_invalid_event_beats_an_unreadable_last_result():
    events = rounds_with_unreadable_last("letzte")
    second = [
        event
        for event in events
        if isinstance(event, dict) and event["type"] == "result"
    ][1]
    del second["result_index"]
    result = _claude_turn(*events)
    assert result.status is TurnStatus.NONZERO_EXIT
    assert result.usage is None
    assert result.usage_event is None
    assert result.error == (
        "Verbrauchsnachweis fehlt/ungueltig: "
        "results[1].result_index fehlt/ungueltig"
    )
