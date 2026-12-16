"""Attrappen für die Tests von ``scripts/agent-container``."""

import sys
import tomllib
from pathlib import Path

from ki_dev.agent_image_sources import (
    dependency_digest,
    dependency_requirements,
)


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
