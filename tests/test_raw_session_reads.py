"""Gelesene Roh-Sitzungen des Hosts aus dem Werkzeugprotokoll.

Die Erkennung arbeitet nur am Muster im Werkzeugaufruf; der Nachweis
steht in Ergebnisdatei und Logzeile des Aufrufs, nie mit Inhalten oder
Befehlstexten.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from ki_dev.adapter.executors import (
    ClaudeCliAdapter,
    Effort,
    TurnRequest,
    TurnResult,
    TurnStatus,
)
from ki_dev.adapter.executors.contract import TurnBudget
from ki_dev.adapter.executors.raw_session_reads import raw_session_reads
from ki_dev.run_store import RunStore
from ki_dev.runner.call_ledger import CallLedger
from ki_dev.runner.call_records import RecordViolation, load_result
from tests.executors.conftest import FakeRunner
from tests.executors.usage_fakes import claude_result_event

HOME = "/Users/x"
OWN = "b3f1c0de-0000-4000-8000-000000000002"
SECRET = "GEHEIM-123"
FILE = ".claude/projects/x/a.jsonl"
CODEX = ".codex/sessions/2026"
DOTTED = ".claude//projects/./x/a.jsonl"
VALID = ["claude:projects"]


def _reads(*tool_uses: tuple[str, dict], own: str | None = None):
    return raw_session_reads(tool_uses, own, HOME)


@pytest.mark.parametrize(
    "root",
    ["~", "$HOME", "${HOME}", "/home/agent", HOME, HOME + "/"],
)
def test_root_forms_name_the_same_session(root):
    path = f"{root}/.claude/projects/x/a.jsonl"
    assert _reads(("Read", {"file_path": path})) == (
        "claude:projects/x/a.jsonl",
    )


def test_same_session_over_all_forms_and_tools_is_one_entry():
    reads = _reads(
        ("Read", {"file_path": f"~/{FILE}"}),
        ("Read", {"file_path": f"{HOME}/{DOTTED}"}),
        ("Grep", {"pattern": "y", "path": f"$HOME/{FILE}"}),
        ("Bash", {"command": f'cat "${{HOME}}/{FILE}"'}),
        ("Bash", {"command": f"wc -l /home/agent/{FILE}"}),
    )
    assert reads == ("claude:projects/x/a.jsonl",)


@pytest.mark.parametrize(
    ("tool_use", "expected"),
    [
        (
            ("Grep", {"pattern": "y", "path": f"~/{CODEX}"}),
            "codex:sessions/2026",
        ),
        (
            ("Grep", {"pattern": "y", "path": "~/.claude/projects/"}),
            "claude:projects",
        ),
        (
            (
                "Glob",
                {"path": "~/.claude/projects", "pattern": "*/a.jsonl"},
            ),
            "claude:projects",
        ),
        (
            ("Glob", {"pattern": f"/home/agent/{CODEX}/**"}),
            "codex:sessions/2026",
        ),
        (
            ("Bash", {"command": "ls ~/.claude/projects/x/ab*.jsonl"}),
            "claude:projects/x",
        ),
        (
            ("Bash", {"command": "cat ~/.claude/projects/$P/a.jsonl"}),
            "claude:projects",
        ),
    ],
)
def test_directory_target_is_reported_as_directory(tool_use, expected):
    assert _reads(tool_use) == (expected,)


def test_own_session_and_transcripts_are_not_reported():
    other = "c0ffee00-0000-4000-8000-000000000003"
    reads = _reads(
        ("Read", {"file_path": f"~/.claude/projects/p/{OWN}.jsonl"}),
        ("Grep", {"path": f"~/.claude/projects/p/{OWN}"}),
        ("Read", {"file_path": "/home/agent/.local/share/ki-dev/"
                  "transcripts/s.md"}),
        ("Grep", {"pattern": "y", "path": f"{HOME}/.local/share/ki-dev/"
                  "transcripts"}),
        ("Read", {"file_path": f"~/.claude/projects/p/{other}.jsonl"}),
        own=OWN,
    )
    assert reads == (f"claude:projects/p/{other}.jsonl",)


@pytest.mark.parametrize(
    "tool_use",
    [
        ("Read", {"file_path": "~/.claude/settings.json"}),
        ("Read", {"file_path": f"/x/home/agent/{FILE}"}),
        ("Read", {"file_path": "~/.claude/projects-alt/a.jsonl"}),
        ("Read", {"file_path": "~/.claude/projects/../settings.json"}),
        ("Read", {"file_path": ".claude/projects/x/a.jsonl"}),
        ("Read", {"file_path": 7}),
        ("Edit", {"file_path": "~/.claude/projects/x/a.jsonl"}),
        ("Bash", {"command": "cat ~/.c*/projects/x/a.jsonl"}),
        ("Bash", {"command": "echo /tmp/home/agent/.claude/projects"}),
    ],
)
def test_other_targets_are_not_reported(tool_use):
    assert _reads(tool_use) == ()


@pytest.mark.parametrize(
    "command",
    [
        f"cat ~/{FILE},{SECRET}",
        f"tool --in=~/{FILE}",
        f"grep -n x ~/{FILE}:{SECRET}",
        f"cat ~/{FILE}#{SECRET}",
    ],
)
def test_command_text_after_path_is_not_reported(command):
    assert _reads(("Bash", {"command": command})) == (
        "claude:projects/x/a.jsonl",
    )


@pytest.mark.parametrize("sign", [",", "=", ":", "#", "%", "ä"])
def test_part_with_other_sign_ends_the_path(sign):
    path = f"~/.claude/projects/x/a{sign}{SECRET}"
    reads = _reads(("Read", {"file_path": path}))
    assert reads == ("claude:projects/x",)


BOTH = ("claude:projects", "codex:sessions")


@pytest.mark.parametrize(
    ("tool_use", "expected"),
    [
        (("Grep", {"path": "~/.claude"}), ("claude:projects",)),
        (("Grep", {"path": "~/"}), BOTH),
        (("Grep", {"path": "$HOME"}), BOTH),
        (("Grep", {"path": "/home/agent"}), BOTH),
        (("Grep", {"path": HOME}), BOTH),
        (("Grep", {"path": "/home"}), BOTH),
        (("Grep", {"path": "/"}), BOTH),
        (("Bash", {"command": "rg foo ~/.codex"}), ("codex:sessions",)),
        (("Bash", {"command": "rg -l foo ~"}), BOTH),
        (("Bash", {"command": "find ~ -name '*.jsonl'"}), BOTH),
        (("Bash", {"command": "find /home/agent/.claude"}),
         ("claude:projects",)),
    ],
)
def test_search_above_a_root_reports_each_contained_root(
    tool_use, expected
):
    assert _reads(tool_use) == expected


@pytest.mark.parametrize(
    "tool_use",
    [
        ("Read", {"file_path": "~/.claude"}),
        ("Glob", {"path": "~", "pattern": "**/*.jsonl"}),
        ("Grep", {"path": "~/.cache"}),
        ("Grep", {"path": "/tmp"}),
        ("Bash", {"command": "ls ~/.claude"}),
        ("Bash", {"command": "cd ~"}),
        ("Bash", {"command": "grep -r foo ~/.claude"}),
        ("Bash", {"command": "rg foo ~/.c*"}),
        ("Bash", {"command": "rg foo $HOMEDIR"}),
        ("Bash", {"command": "myrg foo ~"}),
    ],
)
def test_other_ancestors_are_not_reported(tool_use):
    assert _reads(tool_use) == ()


def test_relative_home_is_rejected():
    with pytest.raises(ValueError, match="home"):
        raw_session_reads((), None, "")


def _stream(*blocks: dict, **result: object) -> str:
    assistant = {
        "type": "assistant",
        "message": {"role": "assistant", "content": list(blocks)},
    }
    event = claude_result_event(
        **{"num_turns": 1, "session_id": OWN, **result}
    )
    return "\n".join(
        json.dumps(line)
        for line in ({"type": "system", "subtype": "init"},
                     assistant, event)
    )


def _tool(name: str, **given: object) -> dict:
    return {"type": "tool_use", "id": "t", "name": name, "input": given}


def _send(stdout: str) -> TurnResult:
    adapter = ClaudeCliAdapter(runner=FakeRunner(
        TurnResult(TurnStatus.OK, 0, stdout, "", (), 1.0)
    ))
    return adapter.send_turn(TurnRequest(
        session_id=OWN,
        message="auftrag",
        model="m",
        effort=Effort.LOW,
        workdir=Path("/work"),
        budget=TurnBudget(),
    ))


def test_adapter_reports_read_of_raw_session_and_stays_ok():
    result = _send(_stream(
        _tool("Read", file_path=f"/home/agent/{FILE}"),
        _tool("Read", file_path=f"/home/agent/.claude/projects/w/{OWN}"
              ".jsonl"),
    ))
    assert result.ok
    assert result.raw_sessions_read == ("claude:projects/x/a.jsonl",)


def test_failed_turn_keeps_the_report():
    result = _send(_stream(
        _tool("Read", file_path="~/.codex/sessions/2026/r.jsonl"),
        is_error=True,
    ))
    assert result.status is TurnStatus.NONZERO_EXIT
    assert result.raw_sessions_read == ("codex:sessions/2026/r.jsonl",)


def test_turn_without_result_line_keeps_the_report():
    stream = "\n".join(_stream(
        _tool("Read", file_path=f"~/{FILE}")
    ).splitlines()[:-1])
    result = _send(stream)
    assert result.status is TurnStatus.NONZERO_EXIT
    assert result.raw_sessions_read == ("claude:projects/x/a.jsonl",)


def test_turn_without_session_id_keeps_the_report():
    adapter = ClaudeCliAdapter(runner=FakeRunner(TurnResult(
        TurnStatus.OK, 0,
        _stream(_tool("Read", file_path=f"~/{FILE}"), session_id=None),
        "", (), 1.0,
    )))
    result = adapter.send_turn(TurnRequest(
        session_id=None, message="auftrag", model="m",
        effort=Effort.LOW, workdir=Path("/work"), budget=TurnBudget(),
    ))
    assert result.status is TurnStatus.NONZERO_EXIT
    assert "Sitzungs-ID fehlt" in result.error
    assert result.raw_sessions_read == ("claude:projects/x/a.jsonl",)


class _NewSessionRunner(FakeRunner):
    """Antwortet mit einem Strom ohne result-Zeile, der die Datei der
    neu angelegten Sitzung und eine fremde Sitzung liest."""

    def __call__(self, argv, **kwargs):
        if "--session-id" in argv:
            own = argv[argv.index("--session-id") + 1]
            stream = _stream(
                _tool("Read", file_path=f"~/.claude/projects/w/{own}"
                      ".jsonl"),
                _tool("Read", file_path=f"~/{FILE}"),
            )
            self.result = TurnResult(
                TurnStatus.OK, 0, "\n".join(stream.splitlines()[:-1]),
                "", (), 1.0,
            )
        return super().__call__(argv, **kwargs)


def test_new_session_without_result_line_omits_own_session():
    adapter = ClaudeCliAdapter(runner=_NewSessionRunner())
    result = adapter.send_turn(TurnRequest(
        session_id=None, message="auftrag", model="m",
        effort=Effort.LOW, workdir=Path("/work"), budget=TurnBudget(),
    ))
    assert result.status is TurnStatus.NONZERO_EXIT
    assert result.raw_sessions_read == ("claude:projects/x/a.jsonl",)


def test_unreadable_tool_block_is_no_report_and_no_failure():
    malformed = {
        "type": "tool_use", "name": "Read", "input": f"~/{FILE}",
    }
    result = _send(_stream(malformed, {"type": "text", "text": "x"}))
    assert result.ok
    assert result.raw_sessions_read == ()


def _finish(tmp_path: Path, result: TurnResult) -> dict:
    ledger = CallLedger(RunStore(tmp_path, "b"))
    ledger.reserve("c-1", "worker", True, "claude-cli")
    ledger.finish("c-1", result, None)
    return load_result(RunStore(tmp_path, "b"), "c-1")


def test_ledger_writes_reads_to_result_file_and_log(tmp_path, caplog):
    result = _send(_stream(
        _tool("Bash", command=f"grep {SECRET} "
              "~/.claude/projects/x/a.jsonl ~/.codex/sessions/2026"),
        _tool("Read", file_path="~/.claude/projects/x/a.jsonl"),
    ))
    with caplog.at_level(logging.INFO, logger="ki_dev.run"):
        written = _finish(tmp_path, result)
    paths = ["claude:projects/x/a.jsonl", "codex:sessions/2026"]
    assert written["status"] == "ok"
    assert written["raw_sessions_read"] == {"count": 2, "paths": paths}
    line = caplog.records[-1].getMessage()
    listed = ", ".join(paths)
    assert line.endswith(f", Roh-Sitzungen gelesen: 2 ({listed})")
    raw = (tmp_path / "b/calls/c-1-result.json").read_text()
    for text in (raw, caplog.text):
        assert SECRET not in text
        assert "grep" not in text


def test_without_reads_result_file_has_no_field(tmp_path, caplog):
    result = _send(_stream(_tool("Read", file_path="/work/a.py")))
    with caplog.at_level(logging.INFO, logger="ki_dev.run"):
        written = _finish(tmp_path, result)
    assert "raw_sessions_read" not in written
    assert "Roh-Sitzungen" not in caplog.text


@pytest.mark.parametrize(
    ("value", "field"),
    [
        ({"count": 0, "paths": VALID}, "raw_sessions_read.count"),
        ({"count": "1", "paths": VALID}, "raw_sessions_read.count"),
        ({"count": True, "paths": VALID}, "raw_sessions_read.count"),
        ({"count": 1, "paths": []}, "raw_sessions_read.paths"),
        ({"count": 1, "paths": [""]}, "raw_sessions_read.paths.0"),
        ({"count": 1, "paths": [3]}, "raw_sessions_read.paths.0"),
        ({"count": 1}, "raw_sessions_read.paths"),
        ({"count": 1, "paths": VALID, "inhalt": SECRET},
         "raw_sessions_read.inhalt"),
        ([SECRET], "raw_sessions_read"),
    ],
)
def test_invalid_reads_are_rejected_with_field_path(
    tmp_path, value, field
):
    store = RunStore(tmp_path, "b")
    calls = tmp_path / "b" / "calls"
    calls.mkdir(parents=True)
    (calls / "c-1-result.json").write_text(json.dumps({
        "status": "ok", "started": True, "duration_s": 1.0,
        "usage": None, "error": None, "raw_sessions_read": value,
    }))
    with pytest.raises(RecordViolation) as caught:
        load_result(store, "c-1")
    assert caught.value.field == field
    assert SECRET not in str(caught.value)
