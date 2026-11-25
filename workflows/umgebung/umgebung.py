"""Paket umgebung: die Op startet tool.py im Paket-.venv."""

from pathlib import Path

from plumbum import local

PACKAGE = Path(__file__).parent
PYTHON = PACKAGE / ".venv" / "bin" / "python"


def run_tool(ctx):
    code, _, _ = local[str(PYTHON)].run(
        [str(PACKAGE / "tool.py"), "input.txt", "output.txt"],
        cwd=ctx.workdir, retcode=None, timeout=600,
    )
    return "produced" if code == 0 else "failed"
