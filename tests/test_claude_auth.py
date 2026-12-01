"""Notfallzugang der Claude-CLI über einen API-Schlüssel
(ki-dev-ablauf-1uv2): Wahl, Schlüsseldatei, Turn-Umgebung, Nachweis und
Kontingent."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ki_dev.adapter.executors.claude_auth import (
    ClaudeAuthError,
    chosen_api_key,
    key_file,
    key_source,
)
from ki_dev.adapter.executors.claude_cli import ClaudeCliAdapter
from ki_dev.adapter.executors.contract import (
    Effort,
    TurnBudget,
    TurnRequest,
    TurnResult,
    TurnStatus,
)
from ki_dev.adapter.executors.quota_contract import QuotaStatus

KEY = "sk-ant-api03-test"
RESETS_AT = 4_000_000_000


def environ(tmp_path, mode="api-key"):
    values = {"XDG_CONFIG_HOME": str(tmp_path / "config")}
    if mode is not None:
        values["KI_DEV_CLAUDE_AUTH"] = mode
    return values


def write_key(tmp_path, text=KEY + "\n", mode=0o600):
    path = key_file(environ(tmp_path))
    path.parent.mkdir(parents=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(mode)
    return path


def test_without_switch_the_subscription_stays(tmp_path):
    write_key(tmp_path)
    assert chosen_api_key(environ(tmp_path, mode=None)) is None
    assert chosen_api_key(environ(tmp_path, mode="abo")) is None


def test_switch_reads_the_key_from_xdg_config(tmp_path):
    path = write_key(tmp_path)
    assert path == tmp_path / "config/ki-dev/anthropic-api-key"
    assert chosen_api_key(environ(tmp_path)) == KEY


@pytest.mark.parametrize(
    ("prepare", "message"),
    [
        (lambda _tmp: None, "fehlt"),
        (lambda tmp: write_key(tmp, mode=0o644), "chmod 600"),
        (lambda tmp: write_key(tmp, text="\n"), "genau einen"),
        (lambda tmp: write_key(tmp, text="a b"), "genau einen"),
    ],
)
def test_unusable_key_file_is_an_error(tmp_path, prepare, message):
    prepare(tmp_path)
    with pytest.raises(ClaudeAuthError, match=message):
        chosen_api_key(environ(tmp_path))


def test_unknown_mode_is_an_error(tmp_path):
    with pytest.raises(ClaudeAuthError, match="erlaubt sind"):
        chosen_api_key(environ(tmp_path, mode="api"))


def init_event(source):
    return json.dumps({
        "type": "system", "subtype": "init", "apiKeySource": source,
    })


def result_event():
    return json.dumps({
        "type": "result", "subtype": "success", "is_error": False,
        "result": "ok", "num_turns": 1, "total_cost_usd": 0.01,
        "session_id": "session-1",
        "usage": {
            "input_tokens": 10, "output_tokens": 2,
            "cache_read_input_tokens": 0,
            "cache_creation_input_tokens": 0,
        },
    })


def five_hour():
    return json.dumps({
        "type": "rate_limit_event",
        "rate_limit_info": {"unifiedWindows": {"five_hour": {
            "utilization": 0.5, "resetsAt": RESETS_AT,
        }}},
    })


class Cli:
    """Runner-Stub: zeichnet die Umgebung jedes Aufrufs auf."""

    def __init__(self, *lines):
        self.lines = lines
        self.envs = []

    def __call__(self, argv, *, env=None, **_kwargs):
        self.envs.append(env)
        stdout = "\n".join(self.lines)
        return TurnResult(
            TurnStatus.OK, 0, stdout, "", tuple(argv), 0.01
        )


def adapter(tmp_path, cli, mode="api-key"):
    claude = ClaudeCliAdapter(
        executable="fake-claude", quota_dir=tmp_path / "quota",
        clock=lambda: 1_000, runner=cli,
        environ=environ(tmp_path, mode),
    )
    claude.probe_executed_version = lambda *_: claude.cli_version_pin
    return claude


def request(tmp_path):
    return TurnRequest(
        session_id="session-1", message="m", model="m",
        effort=Effort.LOW, workdir=Path(tmp_path), budget=TurnBudget(),
        env={"OTHER": "1"},
    )


def test_turn_environment_carries_the_key(tmp_path):
    write_key(tmp_path)
    cli = Cli(init_event("ANTHROPIC_API_KEY"), result_event())
    result = adapter(tmp_path, cli).send_turn(request(tmp_path))
    assert result.ok
    assert cli.envs == [{"OTHER": "1", "ANTHROPIC_API_KEY": KEY}]


def test_subscription_turn_gets_no_key(tmp_path):
    write_key(tmp_path)
    cli = Cli(init_event("none"), result_event())
    claude = adapter(tmp_path, cli, mode=None)
    assert claude.send_turn(request(tmp_path)).ok
    assert cli.envs == [{"OTHER": "1"}]


@pytest.mark.parametrize("source", ["none", None])
def test_turn_without_key_source_fails(tmp_path, source):
    """Meldet die CLI den Schlüssel nicht als Quelle, lief der Turn
    womöglich über das Abo: das ist ein Fehler, kein Erfolg."""
    write_key(tmp_path)
    lines = [result_event()]
    if source is not None:
        lines.insert(0, init_event(source))
    result = adapter(tmp_path, Cli(*lines)).send_turn(request(tmp_path))
    assert not result.ok
    assert "apiKeySource" in result.error
    assert KEY not in result.error


def test_api_key_turn_measures_no_subscription_window(tmp_path):
    """Kein Abo-Wert, auch kein kontoweiter Ersatz aus Abo-Sitzungen,
    und ein Turn über den Schlüssel legt keinen ab."""
    write_key(tmp_path)
    cli = Cli(
        init_event("ANTHROPIC_API_KEY"), five_hour(), result_event()
    )
    claude = adapter(tmp_path, cli)
    claude.send_turn(request(tmp_path))
    assert not (tmp_path / "quota").exists()
    subscription = adapter(
        tmp_path, Cli(five_hour(), result_event()), mode=None
    )
    subscription.send_turn(request(tmp_path))
    measurement = claude.measure_quota("session-1")
    assert measurement.status is QuotaStatus.PENDING
    assert "kein Abo-Kontingent" in measurement.detail
    assert subscription.measure_quota("session-1").status is (
        QuotaStatus.MEASURED
    )


def test_unusable_choice_halts_before_the_first_turn(tmp_path):
    """Die Kontingentmessung vor dem Aufruf nennt den Fehler; der
    Meter macht daraus einen Halt ohne Aufruf."""
    measurement = adapter(tmp_path, Cli()).measure_quota(None)
    assert measurement.status is QuotaStatus.UNAVAILABLE
    assert "fehlt" in measurement.detail


def test_key_source_reads_only_the_init_event():
    source = key_source(init_event("ANTHROPIC_API_KEY"))
    assert source == "ANTHROPIC_API_KEY"
    assert key_source(result_event()) is None
    assert key_source("kein json\n" + init_event("none")) == "none"
