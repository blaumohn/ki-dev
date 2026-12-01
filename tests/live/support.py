"""Gemeinsame Live-Fixtures; Profildaten auch offline prüfbar."""

import json
import os
import shutil
import subprocess
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from ki_dev.adapter.executors.claude_auth import (
    ClaudeAuthError,
    chosen_api_key,
)

ROOT = Path(__file__).resolve().parents[2]
# Günstigstes Modell der jeweiligen CLI für diese Live-Tests;
# Terra ist die ausdrückliche Vorgabe für Codex.
MODELS = {"codex": "gpt-6.1-terra", "claude": "claude-haiku-5-5"}
EFFORT = "low"


@contextmanager
def container_workspace():
    """Wegwerfprojekt unter einer Docker-freigegebenen Wurzel."""
    configured = os.environ.get("KI_DEV_LIVE_TMP")
    root = (
        Path(configured) if configured else ROOT / ".local/var/live-tmp"
    )
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="container-", dir=root) as directory:
        yield Path(directory)


@dataclass(frozen=True)
class LivePaths:
    target: Path
    work: Path


@pytest.fixture(params=["codex", "claude"],
                ids=["codex-terra", "claude-haiku"])
def executor(request):
    return request.param


@pytest.fixture
def live_paths(tmp_path):
    return LivePaths(tmp_path / "ziel", tmp_path / "arbeit")


@pytest.fixture
def live_profile(tmp_path, live_paths, executor):
    """Gleiches echtes Modell für Worker und Review, enge Grenzen."""
    quote = json.dumps
    roles = "".join(
        f'[{role}]\nexecutor = "{executor}"\n'
        f'model = "{MODELS[executor]}"\neffort = "{EFFORT}"\n'
        for role in ("worker", "review")
    )
    path = tmp_path / "live.toml"
    path.write_text(
        f'workdir = {quote(str(live_paths.work))}\n'
        'access_profile = "write"\n'
        '[limits]\nmax_agent_calls = 6\n'
        'max_claude_cost_usd = 0.5\nmin_remaining_percent = 25\n'
        + roles
        + '[finalization]\n'
        f'target_workdir = {quote(str(live_paths.target))}\n'
        'target_ref = "refs/heads/main"\n'
        'commit_message = "HALLO.md anlegen (Live-Test)"\n'
        '[[tests]]\nname = "smoke"\n'
        f'argv = [{quote(sys.executable)}, "-c", "print(1)"]\n'
        'timeout_s = 10\n',
        encoding="utf-8",
    )
    return path


@pytest.fixture
def live_env():
    """Dieselbe Bereinigung wie make readme-live, auch bei pytest."""
    result = subprocess.run(
        ["bash", str(ROOT / "scripts/live-env.sh"),
         str(ROOT / ".venv/bin"), "env", "-0"],
        check=True, capture_output=True,
    )
    env = dict(
        item.split("=", 1)
        for item in os.fsdecode(result.stdout).split("\0") if item
    )
    env["PYTHONPATH"] = str(ROOT / "src")
    # Niemals ein Beads-Projekt des aufrufenden Verwalters verwenden.
    for name in list(env):
        if name.startswith(("BEADS_", "BD_")):
            env.pop(name)
    return env


def require_login(executor, env):
    """Verbrauchsfreie CLI-Statusabfrage vor jedem Agentenlauf."""
    if not shutil.which(executor, path=env["PATH"]):
        pytest.skip(f"{executor}: CLI fehlt im PATH")
    args = (["login", "status"] if executor == "codex"
            else ["auth", "status", "--json"])
    result = subprocess.run(
        [executor, *args], env=env, capture_output=True,
        text=True, timeout=30,
    )
    if result.returncode == 1:
        pytest.skip(f"{executor}: Anmeldung fehlt (CLI-Status)")
    assert result.returncode == 0, (
        f"{executor}: Anmeldestatus nicht prüfbar "
        f"(Exit {result.returncode})"
    )
    if (executor == "claude"
            and not json.loads(result.stdout)["loggedIn"]):
        pytest.skip("claude: Anmeldung fehlt (loggedIn=false)")


@pytest.fixture
def live_cli(executor, live_env):
    require_login(executor, live_env)


def require_claude_access(env):
    """Zugang, den der Claude-Adapter mit ``env`` wählt, vor dem Aufruf.

    Mit ``KI_DEV_CLAUDE_AUTH=api-key`` zählt die Schlüsselwahl des
    Adapters; ``loggedIn`` kennt den Schlüssel nicht. Eine unbrauchbare
    Wahl ist ein Fehlschlag, kein übersprungener Test. Sonst gilt die
    Abo-Anmeldung wie bei ``require_login``.
    """
    try:
        key = chosen_api_key(env)
    except ClaudeAuthError as exc:
        pytest.fail(f"claude: {exc}")
    if key is None:
        require_login("claude", env)
