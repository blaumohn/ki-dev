"""Nachgestelltes docker für Läufe aus ``ki-dev-examples anlegen``.

Hält den Umsetzer-Turn fest und beantwortet die Startprüfungen des
Containers (Labels ki-dev.bd-commit und ki-dev.deps, Sichtbarkeit,
Paketprüfung, CLI-Version).
"""

import json
import os
import sys
from pathlib import Path

import pytest

from ki_dev.adapter.executors import ClaudeCliAdapter
from ki_dev.runner import container
from ki_dev.tool_versions import load_tool_versions
from tests.agent_container_fakes import deps_label
from tests.container_probe import package_report
from tests.executors.usage_fakes import claude_result_event

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def launcher_trace(tmp_path, monkeypatch):
    """Ersetzt Docker am Prozessrand und hält den Umsetzer-Turn fest."""
    home = tmp_path / "agent-auth"
    for name in (".claude", ".codex", ".gemini"):
        (home / name).mkdir(parents=True)
    binary = tmp_path / "docker"
    trace = tmp_path / "worker.json"
    version = ClaudeCliAdapter().cli_version_pin
    bd_commit = load_tool_versions()["BD_COMMIT"]
    deps = deps_label(ROOT / "pyproject.toml")
    answer = json.dumps({"event": "blocked", "feedback": "Testhalt"})
    report = package_report()
    line = json.dumps(claude_result_event(
        result=answer, num_turns=1, total_cost_usd=0.01,
        session_id="019a0000-0000-7000-8000-000000000001",
        usage={
            "input_tokens": 10, "output_tokens": 5,
            "cache_read_input_tokens": 0,
            "cache_creation_input_tokens": 0,
        },
    ))
    binary.write_text(f"""#!{sys.executable}
import json
import os
import sys
from pathlib import Path

args = sys.argv[1:]
if args[:2] == ["image", "inspect"]:
    print("{bd_commit}|{deps}")
    sys.exit(0)
command = args[args.index("agent") + 5:]
if command[:2] == ["test", "-f"]:
    sys.exit(not Path(command[2]).is_file())
if command == ["python", "-m", "ki_dev.package_digest"]:
    print({report!r})
elif command == ["claude", "--version"]:
    print("{version} (Claude Code)")
elif command[:1] == ["claude"]:
    env = {{name: os.environ[name] for name in (
        "HOME", "KI_DEV_AGENT_REPO", "KI_DEV_AGENT_CACHE_DIR",
        "KI_DEV_AGENT_AUTH_HOME",
        "KI_DEV_CLAUDE_STATE",
    ) if name in os.environ}}
    Path({str(trace)!r}).write_text(json.dumps([args, env]))
    print({line!r})
else:
    sys.exit("Unerwarteter Docker-Aufruf")
""", encoding="utf-8")
    binary.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=os.pathsep)
    monkeypatch.setenv("KI_DEV_AGENT_AUTH_HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("KI_DEV_AGENT_CONTAINER", "0")
    monkeypatch.setattr(
        container, "default_launcher",
        lambda: ROOT / "scripts/agent-container",
    )
    return trace
