"""Echter Claude-Turn ohne Werkzeuge für Unter-Agenten.

Zugriffsart host lokal, weil ``bypassPermissions`` Sperren am
ehesten übergehen würde (ki-dev-ablauf-sh1k). Ein Agentenaufruf.
"""

import json
import os

import pytest

from ki_dev.adapter.executors import (
    Access,
    ClaudeCliAdapter,
    Effort,
    TurnRequest,
)
from ki_dev.adapter.executors.contract import TurnBudget
from ki_dev.adapter.executors.process import run_cli_turn
from tests.live.support import MODELS, require_claude_access

pytestmark = pytest.mark.live

# Namen der Unter-Agenten-Werkzeuge; 2.1.332 zeigt Agent als Task.
SUBAGENT_TOOLS = {"Agent", "Workflow", "Task"}


def test_host_turn_without_subagent_tools(
    tmp_path, live_env, monkeypatch
):
    _use_only(live_env, monkeypatch)
    require_claude_access(live_env)
    outputs = []

    def recording(argv, **kwargs):
        result = run_cli_turn(argv, **kwargs)
        outputs.append(result.stdout)
        return result

    adapter = ClaudeCliAdapter(
        runner=recording, environ=live_env,
        quota_dir=tmp_path / "quota",
    )
    turn = adapter.send_turn(TurnRequest(
        session_id=None,
        message="Antworte nur mit OK.",
        model=MODELS["claude"],
        effort=Effort.LOW,
        workdir=tmp_path,
        budget=TurnBudget(max_turns=1, max_budget_usd=0.2),
        access=Access.HOST,
    ))

    assert turn.ok, turn.error
    init = _init_event("\n".join(outputs))
    assert init.get("claude_code_version") == adapter.cli_version_pin
    tools = init.get("tools")
    if not isinstance(tools, list):
        pytest.fail("init-Ereignis ohne Werkzeugliste tools")
    assert not SUBAGENT_TOOLS & set(tools), tools


def _use_only(env, monkeypatch):
    """Der Kindprozess erbt ``os.environ``; dort gilt nur die
    bereinigte Live-Umgebung, ohne Variablen der aufrufenden
    Claude-Sitzung."""
    for name in list(os.environ):
        if name not in env:
            monkeypatch.delenv(name)
    for name, value in env.items():
        monkeypatch.setenv(name, value)


def _init_event(stdout):
    """``system``/``init``-Ereignis der Ausgabe; ohne es Fehlschlag."""
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if (isinstance(event, dict) and event.get("type") == "system"
                and event.get("subtype") == "init"):
            return event
    pytest.fail("kein init-Ereignis in der Ausgabe")
