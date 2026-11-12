"""Skripte importieren ki_dev aus ihrem Checkout (ki-dev-ablauf-fxvk).

Im Worktree-Container zeigt ``PYTHONPATH`` ins Leere; installiert ist
dort die Kopie vom Image-Bau. Ein Skript prüfte sonst alten Code.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

# Lädt das Skript ohne main() und nennt die Herkunft von ki_dev.
PROBE = """
import runpy, sys
runpy.run_path(sys.argv[1], run_name="probe")
print(sys.modules["ki_dev"].__file__)
"""


@pytest.mark.parametrize(
    "script", ["render-flow-diagrams.py", "render-guidelines.py"]
)
def test_script_imports_ki_dev_from_its_checkout(script, tmp_path):
    # -I: weder PYTHONPATH noch das Arbeitsverzeichnis helfen.
    origin = subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            PROBE,
            str(ROOT / "scripts" / script),
        ],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    assert Path(origin).is_relative_to(ROOT / "src")
