"""Attrappen für die Tests von ``scripts/agent-container``."""

import sys


def fake_python(sandbox, path, value):
    """Feste Werkzeugversionen; jeder andere Aufruf (DATA, Bausperre)
    läuft echt, -B hält __pycache__ aus dem Build-Kontext."""
    sandbox.add_executable(
        path,
        f'if [ "$1 $2" = "-m ki_dev.tool_versions" ]; then\n'
        f"  printf '%s\\n' --build-arg {value}; exit\nfi\n"
        f'exec "{sys.executable}" -B "$@"',
    )
