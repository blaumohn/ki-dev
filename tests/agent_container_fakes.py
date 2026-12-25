"""Attrappen für die Tests von ``scripts/agent-container``."""

import shutil
import sys
import tomllib
from pathlib import Path

from ki_dev.agent_image_sources import (
    dependency_digest,
    dependency_requirements,
)

SANDBOX_MODULES = (
    "agent_repo_contract.py", "agent_dev_volumes.py",
    "agent_workspace.py", "xdg_paths.py", "tool_versions.py",
    "config_sources.py", "tool-versions.json", "runtime_version.py",
    "build_lock.py", "agent_image_sources.py", "agent_blind_home.py",
    "agent_session_mounts.py",
    # Laufschutz beim Aufräumen (ki_dev.runner.held_images)
    "run_store.py", "run_folders.py", "flow/__init__.py",
    "flow/binding.py", "strict_schema.py",
    "runner/__init__.py", "runner/limits.py",
    "runner/limit_keys.py", "runner/record_contract.py",
    "runner/held_images.py",
)
"""Teile von ``src/ki_dev``, die das Skript in der Sandbox nutzt."""


def copy_sandbox_modules(source: Path, target: Path):
    for module in SANDBOX_MODULES:
        (target / module).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(source / module, target / module)


def fake_python(sandbox, path, value):
    """Feste Werkzeugversionen; jeder andere Aufruf (DATA, Bausperre)
    läuft echt, -B hält __pycache__ aus dem Build-Kontext."""
    sandbox.add_executable(
        path,
        f'if [ "$1 $2" = "-m ki_dev.tool_versions" ]; then\n'
        f"  printf '%s\\n' --build-arg {value}; exit\nfi\n"
        f'exec "{sys.executable}" -B "$@"',
    )


def deps_label(pyproject: Path) -> str:
    """Label ki-dev.deps eines Images aus diesem pyproject.toml."""
    data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    return dependency_digest(dependency_requirements(data))
