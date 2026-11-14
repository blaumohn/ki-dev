"""Pro Executor eine Umsetzung samt echtem Review und Integration.

Ohne README-Ablauf, Container und Renderer. Nur explizit auf dem
Host ausführen: KI_DEV_LIVE=1 make live-test (verbraucht Kontingent).
"""

import json
import subprocess
import sys

import pytest

from ki_dev.run_store import RunStore

pytestmark = pytest.mark.live


def test_live_run(
    tmp_path, live_project, live_profile, live_paths, live_env
):
    """docs/ausfuehrer-luecken.de.md: Finalisierung bis integrate."""
    runs = tmp_path / "runs"
    result = subprocess.run(
        [sys.executable, "-c", "from ki_dev.cli import main; main()",
         "-f", "implement", "start", live_project,
         "--profile", str(live_profile), "--run-id", "live",
         "--runs-dir", str(runs)],
        cwd=live_paths.work, env=live_env, capture_output=True,
        text=True, timeout=900,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    status = json.loads(result.stdout)
    # Der neue Ablauf nennt den integrierten Endzustand finished.
    assert status["status"] == "finished", status
    assert status["usage"]["calls"] >= 2, status
    assert status["usage"]["tokens"] > 0, status
    events = RunStore(runs, "live").load_events()
    flow_events = [
        e["event"] for e in events if e["region"] == "ablauf"
    ]
    assert "PASS" in flow_events
    assert "integrated" in flow_events
    integrated = subprocess.run(
        ["git", "show", "main:HALLO.md"], cwd=live_paths.target,
        env=live_env, capture_output=True, check=True,
    )
    assert integrated.stdout == b"Hallo\n"
    assert (live_paths.target / "HALLO.md").read_bytes() == b"Hallo\n"
