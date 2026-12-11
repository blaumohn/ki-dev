"""Ob ein Executor Unter-Agenten sperrt, ist eine Eigenschaft seines
Transports (``locks_subagents``) und steuert argv und Übergabe."""

from __future__ import annotations

import re
from pathlib import Path
from unittest.mock import Mock

import pytest

from ki_dev.adapter.chat import ChatCompletion
from ki_dev.adapter.executors import (
    Access,
    ClaudeCliAdapter,
    CodexCliAdapter,
    Effort,
    TurnRequest,
)
from ki_dev.adapter.manual import ManualRelay
from ki_dev.adapter.mock import MockAnswers
from ki_dev.flow.model import load_flow
from ki_dev.handoff.executor_text import handoff_text
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner.call_schema import role_of
from ki_dev.runner.handoff import Handoff
from ki_dev.runner.profile import executors, load_profile
from ki_dev.runner.recipient import relayed, subagents_locked

SRC = Path(__file__).parent.parent / "src" / "ki_dev"
ROLES = {
    "claude": (
        'executor = "claude"\nmodel = "m"\neffort = "low"\n', True,
    ),
    "codex": (
        'executor = "codex"\nmodel = "m"\neffort = "low"\n', False,
    ),
    "openai-http": (
        'executor = "openai-http"\nmodel = "m"\nmax_tokens = 8\n'
        'base_url = "http://127.0.0.1:1"\n', False,
    ),
    "manual": ('executor = "manual"\n', False),
    "inbox": ('executor = "inbox"\n', False),
    "mock": ('executor = "mock"\nanswers = []\n', False),
}


def _request() -> TurnRequest:
    return TurnRequest(
        None, "text", "m", Effort.LOW, Path("/tmp"),
        access=Access.WRITE, new_session_id="n-1",
    )


def _roles(tmp_path):
    sections = "".join(
        f"[{name.replace('-', '_')}]\n{text}"
        for name, (text, _locked) in ROLES.items()
    )
    path = tmp_path / "profile.toml"
    path.write_text(
        'workdir = "/tmp/project"\naccess_profile = "write"\n'
        + sections
        + '[finalization]\ntarget_workdir = "/tmp/target"\n'
        'target_ref = "main"\ncommit_message = "x"\n',
        encoding="utf-8",
    )
    return executors(
        load_profile(path), RunStore(tmp_path, "r"), process=None
    )


def test_every_executor_of_the_profile_names_the_property(tmp_path):
    built = _roles(tmp_path)
    assert {
        name: built[name.replace("-", "_")].locks_subagents
        for name in ROLES
    } == {name: locked for name, (_t, locked) in ROLES.items()}
    assert isinstance(built["openai_http"], ChatCompletion)
    assert isinstance(built["mock"], MockAnswers)
    assert isinstance(built["inbox"], ManualRelay)


def test_transports_name_the_property_once():
    assert ClaudeCliAdapter.locks_subagents is True
    assert CodexCliAdapter.locks_subagents is False


@pytest.mark.parametrize("locked", [True, False])
def test_argv_has_the_lock_exactly_when_the_property_is_true(locked):
    adapter = ClaudeCliAdapter()
    adapter.locks_subagents = locked
    argv = adapter.build_argv(_request())
    assert ("--disallowedTools" in argv) is locked
    if locked:
        assert argv[argv.index("--disallowedTools") + 1] == (
            "Agent,Workflow,Task"
        )


def test_subagents_locked_follows_the_executor_of_the_role(tmp_path):
    flow = load_flow("implement")
    state = next(
        s for s in flow.states if role_of(flow, s) is not None
    )
    role = role_of(flow, state)
    for name, (_text, locked) in ROLES.items():
        agent = _roles(tmp_path)[name.replace("-", "_")]
        assert subagents_locked({role: agent}, flow, state) is locked


def test_a_state_without_role_is_not_locked():
    flow = load_flow("implement")
    state = next(s for s in flow.states if role_of(flow, s) is None)
    assert subagents_locked({}, flow, state) is False


def test_a_role_without_executor_fails_before_any_text(tmp_path):
    flow = load_flow("implement")
    state = next(
        s for s in flow.states if role_of(flow, s) is not None
    )
    role = role_of(flow, state)
    rendering = Mock()
    handoff = Handoff(state, "a-1", {})
    with pytest.raises(RunStoreError) as raised:
        handoff_text(
            rendering, {None: object()}, flow, Mock(), handoff,
            container=False,
        )
    assert f"{state}: kein Executor für die Rolle {role}" in str(
        raised.value
    )
    rendering.text.assert_not_called()
    with pytest.raises(RunStoreError):
        relayed({None: object()}, flow, state)


def test_templates_and_context_name_no_executor():
    # Geprüft werden die Executor-Namen, nach denen die Sperre
    # entscheiden könnte. „manual“ und „inbox“ fehlen mit Absicht: Der
    # Botentext („Adapter manual, du trägst sie weiter“, 2bgu.1) richtet
    # sich an den Überbringer und entscheidet nichts; die Zeile gegen
    # Unter-Agenten folgt allein ``subagents_locked``.
    names = {"claude", "codex", "openai", "mock"}
    holders = [
        path for path in [
            *(SRC / "flow" / "templates").rglob("*.txt"),
            *(SRC / "ops" / "context").rglob("*.py"),
        ]
        if names & set(
            re.findall(r"[a-z]+", path.read_text("utf-8").lower())
        )
    ]
    assert holders == []
