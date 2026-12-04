"""Neue Sitzungen und Dateizugriff je Turn (ohne Anbieterzugang).

Ohne ``session_id`` legt die CLI eine Sitzung an und nennt ihre ID in
der Ausgabe; ``access`` wird zu den Rechten der CLI. Verweigerte
Werkzeuge sind ein Hinweis im Ergebnis und im Laufprotokoll.
"""

from __future__ import annotations

import json
import logging
from dataclasses import replace
from pathlib import Path
from uuid import UUID

import pytest

from ki_dev.adapter.executors import (
    Access,
    ClaudeCliAdapter,
    CodexCliAdapter,
    Effort,
    TurnRequest,
    TurnResult,
    TurnStatus,
)
from ki_dev.adapter.executors.claude_denials import denied_tools
from ki_dev.adapter.executors.claude_usage import claude_stream
from ki_dev.adapter.executors.contract import (
    TurnBudget,
)
from ki_dev.adapter.executors.metering import claude_result
from ki_dev.adapter.executors.quota_contract import (
    QuotaStatus,
)
from ki_dev.run_store import RunStore
from ki_dev.runner.call_ledger import CallLedger

from .conftest import FakeRunner

THREAD = "019a0000-0000-7000-8000-000000000001"


def _request(**over: object) -> TurnRequest:
    base = {
        "session_id": None,
        "message": "auftrag",
        "model": "m",
        "effort": Effort.LOW,
        "workdir": Path("/work"),
        "budget": TurnBudget(),
    }
    base.update(over)
    return TurnRequest(**base)  # type: ignore[arg-type]


def _ok(stdout: str) -> TurnResult:
    return TurnResult(TurnStatus.OK, 0, stdout, "", (), 1.0)


def _codex_events(*, started: bool = True) -> str:
    events = [
        {"type": "thread.started", "thread_id": THREAD},
        {
            "type": "item.completed",
            "item": {"type": "agent_message", "text": "fertig"},
        },
        {
            "type": "turn.completed",
            "usage": {
                "input_tokens": 10,
                "cached_input_tokens": 0,
                "output_tokens": 5,
            },
        },
    ]
    shown = events if started else events[1:]
    return "\n".join(json.dumps(event) for event in shown)


def _claude_turn(turn: TurnResult) -> TurnResult:
    return claude_result(turn, claude_stream(turn.stdout))


def _claude_result(**over: object) -> str:
    value = {
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "result": "fertig",
        "num_turns": 1,
        "total_cost_usd": 0.01,
        "usage": {
            "input_tokens": 10,
            "output_tokens": 5,
            "cache_read_input_tokens": 0,
            "cache_creation_input_tokens": 0,
        },
        "permission_denials": [],
        "session_id": "b3f1c0de-0000-4000-8000-000000000002",
    }
    value.update(over)
    return json.dumps(value)


def test_codex_new_session_runs_exec_without_resume():
    argv = CodexCliAdapter().build_argv(_request())
    assert argv[0] == "exec"
    assert "resume" not in argv
    assert argv[-2:] == ["--json", "-"]


def test_codex_new_session_reports_thread_id():
    runner = FakeRunner(_ok(_codex_events()))
    result = CodexCliAdapter(runner=runner).send_turn(_request())
    assert result.ok
    assert result.session_id == THREAD
    assert result.usage_event.session_id == THREAD


def test_codex_named_session_is_reported_unchanged():
    runner = FakeRunner(_ok(_codex_events(started=False)))
    request = _request(session_id="01J-codex-session")
    result = CodexCliAdapter(runner=runner).send_turn(request)
    assert result.ok
    assert result.session_id == "01J-codex-session"


def test_codex_new_session_without_thread_id_fails_visibly():
    runner = FakeRunner(_ok(_codex_events(started=False)))
    result = CodexCliAdapter(runner=runner).send_turn(_request())
    assert result.status is TurnStatus.NONZERO_EXIT
    assert "thread.started" in result.error


def test_codex_new_session_needs_json_output():
    with pytest.raises(ValueError, match="TurnBudget"):
        CodexCliAdapter(runner=FakeRunner()).send_turn(
            _request(budget=None)
        )


@pytest.mark.parametrize(
    ("access", "sandbox"),
    [
        (Access.READ, 'sandbox_mode="read-only"'),
        (Access.WRITE, 'sandbox_mode="workspace-write"'),
    ],
)
def test_codex_access_becomes_sandbox(access, sandbox):
    for session_id in (None, "01J-codex-session"):
        argv = CodexCliAdapter().build_argv(
            _request(session_id=session_id, access=access)
        )
        assert argv[argv.index(sandbox) - 1] == "-c"


def test_codex_without_access_keeps_cli_setting():
    argv = CodexCliAdapter().build_argv(_request())
    assert not any(arg.startswith("sandbox_mode") for arg in argv)


def test_claude_new_session_chooses_a_uuid():
    runner = FakeRunner(_ok(_claude_result()))
    ClaudeCliAdapter(runner=runner).send_turn(_request())
    assert "--resume" not in runner.calls[-1][0]
    UUID(runner.value_after("--session-id"))


def test_claude_new_session_reports_id_from_result_event():
    runner = FakeRunner(_ok(_claude_result()))
    result = ClaudeCliAdapter(runner=runner).send_turn(_request())
    assert result.ok
    assert result.session_id == "b3f1c0de-0000-4000-8000-000000000002"


def test_claude_new_session_without_reported_id_fails_visibly():
    runner = FakeRunner(_ok(_claude_result(session_id=None)))
    result = ClaudeCliAdapter(runner=runner).send_turn(_request())
    assert result.status is TurnStatus.NONZERO_EXIT
    assert "Sitzungs-ID" in result.error


def test_claude_new_session_needs_stream_output():
    with pytest.raises(ValueError, match="TurnBudget"):
        ClaudeCliAdapter(runner=FakeRunner()).send_turn(
            _request(budget=None)
        )


def test_claude_quota_of_a_new_session_is_pending():
    measurement = ClaudeCliAdapter().measure_quota(None)
    assert measurement.status is QuotaStatus.PENDING


@pytest.mark.parametrize(
    ("access", "args"),
    [
        (Access.READ, ["--tools", "Read,Grep,Glob"]),
        (Access.WRITE, ["--permission-mode", "acceptEdits"]),
    ],
)
def test_claude_access_becomes_tools_or_permission_mode(access, args):
    argv = ClaudeCliAdapter().build_argv(
        _request(access=access, new_session_id="new-session")
    )
    start = argv.index(args[0])
    assert argv[start : start + 2] == args


def test_claude_without_access_keeps_cli_setting():
    argv = ClaudeCliAdapter().build_argv(
        replace(_request(), session_id="s")
    )
    assert "--tools" not in argv
    assert "--permission-mode" not in argv
    disallowed = argv[argv.index("--disallowedTools") + 1]
    assert disallowed == "Agent,Workflow,Task"


@pytest.mark.parametrize(
    "adapter_type", [ClaudeCliAdapter, CodexCliAdapter]
)
def test_failed_new_session_reports_only_the_failure(adapter_type):
    """Ein gescheiterter Start nennt seinen Grund, keine fehlende ID."""
    failed = TurnResult(
        TurnStatus.START_ERROR, None, "", "", (), 0.0,
        error="CLI nicht auffindbar",
    )
    adapter = adapter_type(runner=FakeRunner(failed))
    result = adapter.send_turn(_request())
    assert result.status is TurnStatus.START_ERROR
    assert "CLI nicht auffindbar" in result.error
    assert "Sitzungs-ID" not in result.error
    assert result.session_id is None


# --- Verweigerte Werkzeuge: Hinweis, kein Abbruch --------------------


def _denials(*names: str) -> list[dict[str, object]]:
    return [
        {"tool_name": name, "tool_input": {"command": "GEHEIM-123"}}
        for name in names
    ]


@pytest.mark.parametrize(
    ("over", "answer"),
    [
        ({}, "fertig"),
        ({"structured_output": {"event": "done"}}, '{"event": "done"}'),
    ],
)
def test_valid_answer_with_denied_tools_is_ok(over, answer):
    raw = _claude_result(permission_denials=_denials("Bash"), **over)
    result = _claude_turn(_ok(raw))
    assert result.status is TurnStatus.OK
    assert result.stdout == answer
    assert result.denied_tools == ("Bash",)
    assert result.error is None


@pytest.mark.parametrize(
    ("denials", "names"),
    [
        (_denials("Read", "Bash", "Read"), ("Read", "Bash")),
        ([], ()),
        (None, ()),
    ],
)
def test_denied_tools_are_unique_in_first_order(denials, names):
    value = json.loads(_claude_result(permission_denials=denials))
    if denials is None:
        del value["permission_denials"]
    assert denied_tools(value) == names
    assert _claude_turn(_ok(json.dumps(value))).denied_tools == names


@pytest.mark.parametrize("denials", [_denials("Read", "Bash"), []])
@pytest.mark.parametrize(
    "over",
    [{"is_error": True}, {"subtype": "error_max_turns"}],
)
def test_failed_turn_names_denied_tools(over, denials):
    raw = _claude_result(
        result="Abbruch", permission_denials=denials, **over
    )
    result = _claude_turn(_ok(raw))
    assert result.status is TurnStatus.NONZERO_EXIT
    names = tuple(entry["tool_name"] for entry in denials)
    assert result.denied_tools == names
    suffix = "Berechtigung verweigert: Read, Bash"
    assert result.error.endswith(suffix) == bool(denials)
    assert ("Berechtigung verweigert" in result.error) == bool(denials)


@pytest.mark.parametrize(
    ("denials", "path"),
    [
        ({"tool_input": "GEHEIM-123"}, "permission_denials"),
        (["GEHEIM-123"], "permission_denials/0"),
        (
            [*_denials("Bash"), {"tool_input": "GEHEIM-123"}],
            "permission_denials/1/tool_name",
        ),
        (
            [{"tool_name": " ", "tool_input": "GEHEIM-123"}],
            "permission_denials/0/tool_name",
        ),
        (
            [{"tool_name": "", "tool_input": "GEHEIM-123"}],
            "permission_denials/0/tool_name",
        ),
    ],
)
@pytest.mark.parametrize(
    ("status", "exit_code", "is_error"),
    [
        (TurnStatus.OK, 0, False),
        (TurnStatus.OK, 0, True),
        (TurnStatus.NONZERO_EXIT, 1, False),
    ],
)
def test_invalid_denials_stop_without_raw_values(
    denials, path, status, exit_code, is_error
):
    raw = _claude_result(permission_denials=denials, is_error=is_error)
    result = _claude_turn(
        replace(_ok(raw), status=status, exit_code=exit_code)
    )
    assert result.status is TurnStatus.NONZERO_EXIT
    assert f"permission_denials ungültig: {path}" in result.error
    assert "Verbrauchsnachweis" not in result.error
    assert "GEHEIM-123" not in result.error
    assert result.denied_tools == ()


def _finish(tmp_path: Path, result: TurnResult, provider: str) -> dict:
    ledger = CallLedger(RunStore(tmp_path, "b"))
    ledger.reserve("c-1", "worker", True, provider)
    ledger.finish("c-1", result, None)
    path = tmp_path / "b" / "calls" / "c-1-result.json"
    return json.loads(path.read_text())


def test_denied_tools_reach_result_file_and_log(tmp_path, caplog):
    stream = "\n".join([
        json.dumps({"type": "system", "subtype": "init"}),
        _claude_result(permission_denials=_denials("Bash")),
    ])
    adapter = ClaudeCliAdapter(runner=FakeRunner(_ok(stream)))
    result = adapter.send_turn(_request())
    assert result.ok
    assert result.denied_tools == ("Bash",)
    with caplog.at_level(logging.INFO, logger="ki_dev.run"):
        written = _finish(tmp_path, result, "claude-cli")
    assert written["status"] == "ok"
    assert written["denied_tools"] == ["Bash"]
    assert "verweigerte Werkzeuge: Bash" in caplog.text


@pytest.mark.parametrize(
    ("adapter_type", "stdout", "provider"),
    [
        (ClaudeCliAdapter, _claude_result(), "claude-cli"),
        (CodexCliAdapter, _codex_events(), "codex-cli"),
    ],
)
def test_without_denials_result_file_has_no_field(
    tmp_path, caplog, adapter_type, stdout, provider
):
    adapter = adapter_type(runner=FakeRunner(_ok(stdout)))
    result = adapter.send_turn(_request())
    assert result.ok
    with caplog.at_level(logging.INFO, logger="ki_dev.run"):
        written = _finish(tmp_path, result, provider)
    assert "denied_tools" not in written
    assert "verweigerte Werkzeuge" not in caplog.text
