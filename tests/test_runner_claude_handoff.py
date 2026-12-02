"""Übergabe an Claude: keine Bitte gegen Unter-Agenten, Sperre im argv.

Ob der Transport Unter-Agenten sperrt, steht einmal im Adapter
(``locks_subagents``); dieselbe Eigenschaft steuert das argv und den
Text der Übergabe. Der Lauf nutzt den echten ClaudeCliAdapter mit einer
Fake-CLI, die stdin und argv aufzeichnet. Das Golden lässt sich mit
UPDATE_GOLDEN=1 erneuern.
"""

import json
import os
import sys
from pathlib import Path

import pytest

from ki_dev.adapter.executors.claude_cli import ClaudeCliAdapter
from ki_dev.adapter.executors.contract import (
    ContextMeasurement,
    ContextStatus,
)
from ki_dev.adapter.executors.quota_contract import (
    QuotaMeasurement,
    QuotaStatus,
)
from ki_dev.cli import main
from ki_dev.ops.checks import preflight_output
from tests.test_handoff_golden import _normalized
from tests.test_runner_cli_package import profile
from tests.test_runner_cli_package import project as project_fixture

GOLDEN = Path(__file__).parent / "golden" / "runner"
LINE = "Starte keine Unter-Agenten."
RESULT = json.dumps({
    "type": "result", "subtype": "success", "is_error": False,
    "result": "{}", "num_turns": 1, "total_cost_usd": 0.01,
    "session_id": "5d1b6e7a-0c3f-4a9e-8f2b-7c1d9e4a6b20",
    "permission_denials": [],
    "usage": {
        "input_tokens": 10, "cache_read_input_tokens": 0,
        "cache_creation_input_tokens": 0, "output_tokens": 2,
    },
})


@pytest.fixture
def project(tmp_path, monkeypatch):
    return project_fixture.__wrapped__(tmp_path, monkeypatch)


def _fake_claude(directory: Path) -> tuple[Path, Path]:
    """Fake-CLI: antwortet auf ``--version`` mit dem gepinnten Stand;
    jeder Turn hängt argv und stdin an die Aufzeichnung an und schreibt
    eine Datei in das Arbeitsverzeichnis."""
    executable = directory / "fake-claude"
    record = directory / "claude-turns.jsonl"
    executable.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "if sys.argv[1:] == ['--version']:\n"
        "    print(" + repr(ClaudeCliAdapter.cli_version_pin)
        + " + ' (Claude Code)')\n"
        "    sys.exit(0)\n"
        f"with open({str(record)!r}, 'a') as out:\n"
        "    out.write(json.dumps({'argv': sys.argv[1:],"
        " 'stdin': sys.stdin.read()}) + '\\n')\n"
        "open('result.txt', 'w').write('Ergebnis\\n')\n"
        f"print({RESULT!r})\n",
        encoding="utf-8",
    )
    executable.chmod(0o755)
    return executable, record


def _run_with_claude_worker(tmp_path, project, monkeypatch, capsys):
    monkeypatch.setattr(
        preflight_output, "_MAX_ARGV_DISPLAY_CHARS", 10_000
    )
    monkeypatch.setattr(
        ClaudeCliAdapter, "measure_context",
        lambda *_args: ContextMeasurement(
            ContextStatus.MEASURED, tokens=1
        ),
    )
    monkeypatch.setattr(
        ClaudeCliAdapter, "measure_quota",
        lambda *_args: QuotaMeasurement(
            QuotaStatus.MEASURED, used_percent=0.0,
            resets_at=9_999_999_999,
        ),
    )
    executable, record = _fake_claude(tmp_path)
    path = profile(tmp_path, project)
    path.write_text(path.read_text().replace(
        "[worker]\nexecutor = \"mock\"\nanswers = ['{}', '{}']\n",
        f"[worker]\nexecutor = \"claude\"\n"
        f"executable = {json.dumps(str(executable))}\n"
        "model = \"test-model\"\neffort = \"low\"\n",
    ))
    with pytest.raises(SystemExit) as caught:
        main([
            "-f", "implement", "start", "x-1",
            "--profile", str(path), "--run-id", "r7",
            "--runs-dir", str(tmp_path / "runs"),
        ])
    out = capsys.readouterr()
    assert caught.value.code == 0, out.out + out.err
    assert json.loads(out.out)["status"] == "finished"
    return [
        json.loads(line)
        for line in record.read_text().splitlines()
    ]


def test_claude_handoff_has_no_line_and_the_cli_locks_subagents(
    tmp_path, project, monkeypatch, capsys,
):
    (turn,) = _run_with_claude_worker(
        tmp_path, project, monkeypatch, capsys
    )

    actual = _normalized(turn["stdin"], tmp_path)
    assert LINE not in actual
    assert "Bead: x-1 - Auftrag\n\nDie Beads-ID" in actual
    golden = GOLDEN / "implement-worker-claude.txt"
    if os.environ.get("UPDATE_GOLDEN") == "1":
        golden.write_text(actual, encoding="utf-8")
    assert actual == golden.read_text(encoding="utf-8")
    argv = turn["argv"]
    assert ClaudeCliAdapter.locks_subagents is True
    assert argv[argv.index("--disallowedTools") + 1] == (
        "Agent,Workflow,Task"
    )


def test_golden_differs_from_the_unlocked_one_only_by_the_line():
    unlocked = (GOLDEN / "implement-worker.txt").read_text("utf-8")
    locked = (GOLDEN / "implement-worker-claude.txt").read_text("utf-8")
    assert unlocked.replace(f"\n{LINE}", "", 1) == locked
