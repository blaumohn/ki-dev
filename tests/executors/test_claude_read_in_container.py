"""Claude-Rechte: Shell im Container, Lesewerkzeuge auf dem Host."""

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


@pytest.mark.parametrize("session_id", [None, "review-session"])
@pytest.mark.parametrize("budget", [None, TurnBudget()])
@pytest.mark.parametrize("in_container", [False, True])
@pytest.mark.parametrize("access", [Access.READ, Access.WRITE, None])
def test_access_arguments(session_id, budget, in_container, access):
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
    assert "--disallowedTools" not in argv
    if access is Access.WRITE:
        mode = argv[argv.index("--permission-mode") + 1]
        assert mode == "acceptEdits"
    else:
        assert "--permission-mode" not in argv
