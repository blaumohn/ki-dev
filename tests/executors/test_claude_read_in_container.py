"""Claude-Rechte: Shell im Container, Lesewerkzeuge auf dem Host;
Unter-Agenten sind überall gesperrt."""

from pathlib import Path

import pytest

from ki_dev.adapter.executors import (
    Access,
    ClaudeCliAdapter,
    Effort,
    TurnRequest,
)
from ki_dev.adapter.executors.container import ContainerProcess
from ki_dev.adapter.executors.contract import TurnBudget

# Belegt mit Claude Code 2.1.332: ``init`` zeigt das Agent-Werkzeug
# als ``Task`` neben ``Workflow`` (ki-dev-ablauf-sh1k).
SUBAGENT_TOOLS = "Agent,Workflow,Task"


@pytest.mark.parametrize("session_id", [None, "review-session"])
@pytest.mark.parametrize("budget", [None, TurnBudget()])
@pytest.mark.parametrize(
    ("access", "in_container"),
    [
        (access, in_container)
        for access in (Access.READ, Access.WRITE, Access.HOST, None)
        for in_container in (False, True)
        # host nur ohne Container (test_access_host.py)
        if not (access is Access.HOST and in_container)
    ],
)
def test_access_arguments(session_id, budget, access, in_container):
    request = TurnRequest(
        session_id=session_id,
        new_session_id=None if session_id else "new-session",
        message="Bead und Diff lesen",
        model="claude-haiku-4-5",
        effort=Effort.LOW,
        workdir=Path("/work"),
        budget=budget,
        access=access,
        process=(
            ContainerProcess(Path("/opt/agent-container"), "agent:test")
            if in_container else None
        ),
    )

    argv = ClaudeCliAdapter().build_argv(request)

    if access is Access.READ and not in_container:
        assert argv[argv.index("--tools") + 1] == "Read,Grep,Glob"
    else:
        assert "--tools" not in argv
        assert "Read,Grep,Glob" not in argv
    assert "--allowedTools" not in argv
    assert argv.count("--disallowedTools") == 1
    assert argv[argv.index("--disallowedTools") + 1] == SUBAGENT_TOOLS
    if access in _MODES:
        mode = argv[argv.index("--permission-mode") + 1]
        assert mode == _MODES[access]
    else:
        assert "--permission-mode" not in argv


_MODES = {Access.WRITE: "acceptEdits", Access.HOST: "bypassPermissions"}
