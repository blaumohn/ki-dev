"""Kontingent der Claude-CLI (ki-dev-ablauf-6700.1): Ablage mit
Messzeit, auch einer neuen Sitzung, und Limitfehler als Tatsache."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path

import pytest

from ki_dev.adapter.executors.claude_cli import ClaudeCliAdapter
from ki_dev.adapter.executors.codex_cli import CodexCliAdapter
from ki_dev.adapter.executors.contract import (
    Effort,
    TurnBudget,
    TurnRequest,
    TurnResult,
    TurnStatus,
)
from ki_dev.adapter.executors.quota_contract import (
    QuotaStatus,
)

RESETS_AT = 4_000_000_000
RESETS_ISO = datetime.fromtimestamp(RESETS_AT, tz=UTC).isoformat()
NOW = 1_000
LIMIT = "You've hit your 5-hour limit · resets 3pm (Europe/Berlin)"


def rate_limit(window="five_hour", **fields):
    return json.dumps({
        "type": "rate_limit_event",
        "rate_limit_info": {"unifiedWindows": {window: fields}},
    })


def five_hour(utilization=0.25, resets_at=RESETS_AT):
    return rate_limit(utilization=utilization, resetsAt=resets_at)


def result_event(text="ok", *, error=False, session_id="session-1"):
    event = {
        "type": "result",
        "subtype": "success",
        "is_error": error,
        "result": text,
        "num_turns": 1,
        "total_cost_usd": 0.01,
        "usage": {
            "input_tokens": 10, "output_tokens": 2,
            "cache_read_input_tokens": 0,
            "cache_creation_input_tokens": 0,
        },
    }
    if session_id is not None:
        event["session_id"] = session_id
    return json.dumps(event)


def limit_failure(text=LIMIT, *lines):
    """Gescheiterter Turn einer neuen Sitzung: Claude nennt keine ID."""
    return [*lines, result_event(text, error=True, session_id=None)]


class Cli:
    """Runner-Stub: gibt je Aufruf die nächsten ``stream-json``-Zeilen
    aus und zeichnet argv und Eingabe auf."""

    def __init__(self, *outputs, exit_code=1):
        self.outputs = list(outputs)
        self.exit_code = exit_code
        self.calls = []

    def __call__(self, argv, *, stdin, **_kwargs):
        self.calls.append((argv, stdin))
        lines = self.outputs.pop(0)
        if callable(lines):
            lines = lines(stdin)
        status = TurnStatus.NONZERO_EXIT if self.exit_code else (
            TurnStatus.OK
        )
        return TurnResult(
            status, self.exit_code, "\n".join(lines), "", tuple(argv),
            0.01,
        )

    def session_id(self, call=-1):
        argv = self.calls[call][0]
        return argv[argv.index("--session-id") + 1]


def adapter(tmp_path, cli, now=NOW):
    claude = ClaudeCliAdapter(
        executable="fake-claude", quota_dir=tmp_path / "quota",
        clock=lambda: now, runner=cli,
    )
    claude.probe_executed_version = lambda *_: claude.cli_version_pin
    return claude


def request(tmp_path, session_id=None):
    return TurnRequest(
        session_id=session_id, message="m", model="m",
        effort=Effort.LOW, workdir=Path(tmp_path), budget=TurnBudget(),
    )


def stored(tmp_path):
    return {
        path.stem: json.loads(path.read_text(encoding="utf-8"))
        for path in (tmp_path / "quota").glob("*.json")
    }


@pytest.mark.parametrize("exit_code", [1, 0])
def test_limit_of_new_session_is_stored_under_chosen_id(
    tmp_path, exit_code
):
    """Kriterien 7, 8 und 12: über den echten Adapter."""
    cli = Cli(
        limit_failure(LIMIT, five_hour(1.02)), exit_code=exit_code
    )
    result = adapter(tmp_path, cli).send_turn(request(tmp_path))

    assert not result.ok
    assert result.quota_exhausted
    assert result.quota_resets == RESETS_ISO
    assert stored(tmp_path) == {
        cli.session_id(): {
            "used_percent": 100.0,
            "resets_at": RESETS_AT,
            "measured_at": NOW,
        }
    }


def test_successful_turn_stores_measured_at_of_the_clock(tmp_path):
    cli = Cli([five_hour(0.25), result_event()], exit_code=0)
    claude = adapter(tmp_path, cli, now=1_234.9)
    assert claude.send_turn(request(tmp_path, "session-1")).ok
    assert stored(tmp_path)["session-1"]["measured_at"] == 1_234
    assert claude.measure_quota("session-1").used_percent == 25.0


def test_new_session_stores_under_chosen_id_on_success(tmp_path):
    cli = Cli(
        [five_hour(), result_event(session_id="other")], exit_code=0
    )
    adapter(tmp_path, cli).send_turn(request(tmp_path))
    assert list(stored(tmp_path)) == [cli.session_id()]


def test_clock_decides_whether_the_window_expired(tmp_path):
    cli = Cli([five_hour(), result_event()], exit_code=0)
    adapter(tmp_path, cli).send_turn(request(tmp_path, "session-1"))
    later = adapter(tmp_path, Cli(), now=RESETS_AT)
    status = later.measure_quota("session-1").status
    assert status is QuotaStatus.PENDING


def test_stored_value_without_measured_at_stays_measured(tmp_path):
    path = tmp_path / "quota" / "session-1.json"
    path.parent.mkdir()
    path.write_text(json.dumps(
        {"used_percent": 40.0, "resets_at": RESETS_AT}
    ))
    measurement = adapter(tmp_path, Cli()).measure_quota("session-1")
    assert measurement.status is QuotaStatus.MEASURED
    assert measurement.used_percent == 40.0


@pytest.mark.parametrize(
    ("value", "field", "raw"),
    [
        ({"used_percent": 150, "resets_at": RESETS_AT}, "used_percent",
         "150"),
        ({"used_percent": 40, "resets_at": "x9x"}, "resets_at", "x9x"),
        ({"used_percent": 40}, "resets_at", None),
        ({"used_percent": 40, "resets_at": RESETS_AT,
          "measured_at": -77}, "measured_at", "-77"),
        ([12345], "(Wurzel)", "12345"),
        ('{"used_percent": NaN, "resets_at": 4000000000}',
         "used_percent", "NaN"),
        ('{"used_percent": 40, "resets_at": Infinity}',
         "resets_at", "Infinity"),
        ('{"used_percent": 40, "resets_at": 4000000000.0}',
         "resets_at", "4000000000"),
        ('{"used_percent": 40, "resets_at": 4000000000, '
         '"measured_at": 5.0}', "measured_at", "5.0"),
    ],
)
def test_invalid_stored_value_is_unavailable_with_path(
    tmp_path, value, field, raw
):
    path = tmp_path / "quota" / "session-1.json"
    path.parent.mkdir()
    text = value if isinstance(value, str) else json.dumps(value)
    path.write_text(text)
    measurement = adapter(tmp_path, Cli()).measure_quota("session-1")
    assert measurement.status is QuotaStatus.UNAVAILABLE
    assert field in measurement.detail
    if raw is not None:
        assert raw not in measurement.detail


@pytest.mark.parametrize(
    "event",
    [
        rate_limit(resetsAt=RESETS_AT),
        rate_limit(utilization="0.5", resetsAt=RESETS_AT),
        rate_limit(utilization=0.5, resetsAt=float(RESETS_AT)),
        rate_limit("seven_day", utilization=0.5, resetsAt=RESETS_AT),
        json.dumps({"type": "rate_limit_event", "rate_limit_info": {
            "five_hour": {"utilization": 0.5, "resetsAt": RESETS_AT},
        }}),
    ],
)
def test_incomplete_window_is_no_measurement(tmp_path, event):
    """Kriterium 3: kein Messwert, keine Ablage, CLI-Text im Grund."""
    cli = Cli(limit_failure(LIMIT, event))
    result = adapter(tmp_path, cli).send_turn(request(tmp_path))
    assert stored(tmp_path) == {}
    assert result.quota_resets == "3pm (Europe/Berlin)"


def test_only_the_last_rate_limit_event_counts(tmp_path):
    cli = Cli([five_hour(0.25), rate_limit(resetsAt=RESETS_AT),
               result_event()], exit_code=0)
    adapter(tmp_path, cli).send_turn(request(tmp_path, "session-1"))
    assert stored(tmp_path) == {}


@pytest.mark.parametrize(
    ("text", "resets"),
    [
        (LIMIT, "3pm (Europe/Berlin)"),
        ("You’ve hit your weekly limit · resets Mon 9am", "Mon 9am"),
        ("You've hit your 5-hour limit", None),
        ("You've hit your 5-hour limit · resets " + "x" * 100,
         "x" * 80),
        ("You've hit your 5-hour limit · resets 3pm\nmehr", "3pm"),
    ],
)
def test_limit_without_window_names_cli_text(tmp_path, text, resets):
    """Kriterien 2 und 4 am Adapter."""
    result = adapter(tmp_path, Cli(limit_failure(text))).send_turn(
        request(tmp_path)
    )
    assert result.quota_exhausted
    assert result.quota_resets == resets


def test_other_account_limit_ignores_five_hour_reset(tmp_path):
    text = "You've hit your weekly limit · resets Mon 9am"
    cli = Cli(limit_failure(text, five_hour()))
    result = adapter(tmp_path, cli).send_turn(request(tmp_path))
    assert result.quota_resets == "Mon 9am"
    assert list(stored(tmp_path)) == [cli.session_id()]


@pytest.mark.parametrize(
    "lines",
    [
        limit_failure("API Error: 429 rate_limit_error"),
        [json.dumps({**json.loads(result_event("x", error=True)),
                     "errors": [LIMIT]})],
    ],
)
def test_similar_failure_is_no_account_limit(tmp_path, lines):
    """Nur das Textfeld ``result`` zählt, nicht ``errors``."""
    result = adapter(tmp_path, Cli(lines)).send_turn(request(tmp_path))
    assert not result.ok
    assert not result.quota_exhausted
    assert result.quota_resets is None


def test_limit_text_in_successful_answer_is_no_failure(tmp_path):
    cli = Cli([result_event(LIMIT)], exit_code=0)
    result = adapter(tmp_path, cli).send_turn(request(tmp_path, "s-1"))
    assert result.ok
    assert not result.quota_exhausted


def test_new_session_argv_needs_the_chosen_id(tmp_path):
    with pytest.raises(ValueError, match="new_session_id"):
        ClaudeCliAdapter().build_argv(request(tmp_path))
    with pytest.raises(ValueError, match="new_session_id"):
        TurnRequest(
            session_id="s-1", new_session_id="n-1", message="m",
            model="m", effort=Effort.LOW, workdir=Path(tmp_path),
        )


# --- Kontoweiter Ersatzwert (ki-dev-ablauf-6700.2) -------------------


def put(tmp_path, name, value, mtime=None):
    path = tmp_path / "quota" / f"{name}.json"
    path.parent.mkdir(exist_ok=True)
    text = value if isinstance(value, str) else json.dumps(value)
    path.write_text(text)
    if mtime is not None:
        os.utime(path, (mtime, mtime))


def value(used, measured_at=None, resets_at=RESETS_AT):
    stored = {"used_percent": used, "resets_at": resets_at}
    if measured_at is not None:
        stored["measured_at"] = measured_at
    return stored


def test_new_session_gets_the_latest_account_value(tmp_path):
    put(tmp_path, "a", value(30.0, measured_at=900))
    put(tmp_path, "b", value(60.0, measured_at=950))
    put(tmp_path, "c", value(10.0, measured_at=800))
    measurement = adapter(tmp_path, Cli()).measure_quota(None)
    assert measurement.status is QuotaStatus.ACCOUNT
    assert (measurement.used_percent, measurement.measured_at) == (
        60.0, 950,
    )


def test_values_without_measured_at_are_skipped_despite_mtime(tmp_path):
    put(tmp_path, "old", value(20.0, measured_at=500), mtime=1)
    put(tmp_path, "new", value(90.0), mtime=NOW)
    measurement = adapter(tmp_path, Cli()).measure_quota(None)
    assert measurement.used_percent == 20.0


def test_expired_account_values_are_skipped(tmp_path):
    put(tmp_path, "gone", value(90.0, measured_at=990, resets_at=NOW))
    put(tmp_path, "open", value(20.0, measured_at=500))
    used = adapter(tmp_path, Cli()).measure_quota(None).used_percent
    assert used == 20.0
    put(tmp_path, "open", value(20.0, measured_at=500, resets_at=NOW))
    status = adapter(tmp_path, Cli()).measure_quota(None).status
    assert status is QuotaStatus.PENDING


def test_invalid_account_values_are_counted_without_raw_value(tmp_path):
    put(tmp_path, "a", value(150.0, measured_at=999))
    put(tmp_path, "b", '{"used_percent": NaN, "resets_at": 7}')
    put(tmp_path, "c", "x9x-kaputt")
    put(tmp_path, "d", value(20.0, measured_at=500))
    measurement = adapter(tmp_path, Cli()).measure_quota(None)
    assert measurement.used_percent == 20.0
    assert "3 ungueltige Ablagen" in measurement.detail
    for raw in ("150", "NaN", "x9x"):
        assert raw not in measurement.detail
    (tmp_path / "quota" / "d.json").unlink()
    pending = adapter(tmp_path, Cli()).measure_quota(None)
    assert pending.status is QuotaStatus.PENDING
    assert "3 ungueltige Ablagen" in pending.detail


def test_invalid_own_value_is_no_reason_for_the_account_value(tmp_path):
    put(tmp_path, "own", value(150.0))
    put(tmp_path, "other", value(20.0, measured_at=999))
    status = adapter(tmp_path, Cli()).measure_quota("own").status
    assert status is QuotaStatus.UNAVAILABLE


@pytest.mark.parametrize("measured_at", [None, 1])
def test_own_session_value_stays_measured(tmp_path, measured_at):
    """Ohne Messzeit oder älter als jedes Höchstalter: die eigene
    Sitzung gilt, auch neben einer jüngeren fremden Ablage."""
    put(tmp_path, "own", value(40.0, measured_at=measured_at))
    put(tmp_path, "other", value(99.0, measured_at=5_000))
    measurement = adapter(tmp_path, Cli(), 5_000).measure_quota("own")
    assert measurement.status is QuotaStatus.MEASURED
    assert (measurement.used_percent, measurement.measured_at) == (
        40.0, None,
    )


def test_real_adapters_report_account_and_pending(
    tmp_path, monkeypatch
):
    claude = adapter(tmp_path, Cli())
    assert claude.measure_quota(None).status is QuotaStatus.PENDING
    put(tmp_path, "other", value(20.0, measured_at=999))
    assert claude.measure_quota(None).status is QuotaStatus.ACCOUNT
    assert claude.measure_quota("own").status is QuotaStatus.ACCOUNT
    later = adapter(tmp_path, Cli(), now=RESETS_AT)
    assert later.measure_quota(None).status is QuotaStatus.PENDING
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    codex = CodexCliAdapter().measure_quota(None)
    assert codex.status is QuotaStatus.PENDING
