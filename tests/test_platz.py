"""scripts/platz: Messen ändert nichts, --raeumen schont Caches."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "platz"

FAKE_DOCKER = """#!/bin/sh
echo "$*" >> "$FAKE_LOG/docker-calls"
if [ "$1 $2" = "context show" ]; then echo colima; fi
if [ "$1" = ps ]; then
  case "$*" in *service=dev-smoke*) printf 'c1\\nc2\\n' ;; esac
fi
exit 0
"""

FAKE_COLIMA = """#!/bin/sh
echo "$*" >> "$FAKE_LOG/colima-calls"
case "$*" in
  *findmnt*) cat "$FAKE_LOG/mount-options" ;;
  *"df -m"*) printf 'Used\\n 41000\\n' ;;
esac
exit 0
"""


@pytest.fixture
def run_platz(tmp_path):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    tools = (("docker", FAKE_DOCKER), ("colima", FAKE_COLIMA))
    for name, body in tools:
        tool = fake_bin / name
        tool.write_text(body, encoding="utf-8")
        tool.chmod(0o755)
    (tmp_path / "mount-options").write_text(
        "rw,relatime,discard\n", encoding="utf-8"
    )

    def run(*args: str) -> subprocess.CompletedProcess[str]:
        env = {
            **os.environ,
            "PATH": f"{fake_bin}{os.pathsep}{os.environ['PATH']}",
            "FAKE_LOG": str(tmp_path),
            "COLIMA_HOME": str(tmp_path / "colima"),
        }
        return subprocess.run(
            [str(SCRIPT), *args],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    return run


def no_discard(tmp_path: Path) -> None:
    options = tmp_path / "mount-options"
    options.write_text("rw,relatime\n", encoding="utf-8")


def calls(tmp_path: Path, tool: str) -> list[str]:
    log = tmp_path / f"{tool}-calls"
    if not log.exists():
        return []
    return log.read_text(encoding="utf-8").splitlines()


def test_messen_loescht_nichts(run_platz, tmp_path):
    result = run_platz()

    assert result.returncode == 0, result.stderr
    assert "discard: aktiv" in result.stdout
    changing = [
        call
        for call in calls(tmp_path, "docker")
        if call.split()[0] in {"rm", "rmi"} or "prune" in call
    ]
    assert changing == []
    assert not [c for c in calls(tmp_path, "colima") if "fstrim" in c]


def test_fehlendes_discard_nennt_abhilfe(run_platz, tmp_path):
    no_discard(tmp_path)

    result = run_platz()

    assert "discard: FEHLT" in result.stdout
    assert "mount -o remount,discard /mnt/lima-colima" in result.stdout


def test_raeumen_laesst_download_caches_und_benannte_images(
    run_platz, tmp_path
):
    result = run_platz("--raeumen")

    assert result.returncode == 0, result.stderr
    docker = calls(tmp_path, "docker")
    assert "rm c1 c2" in docker
    assert "image prune -f" in docker
    assert (
        "buildx prune -f --filter until=336h"
        " --filter type!=exec.cachemount" in docker
    )
    for call in docker:
        assert "volume" not in call, call
        assert "system prune" not in call, call
        assert " -a" not in call or call.startswith("ps "), call
        assert "--all" not in call, call


def test_raeumen_trimmt_nur_ohne_discard(run_platz, tmp_path):
    run_platz("--raeumen")
    assert not [c for c in calls(tmp_path, "colima") if "fstrim" in c]

    no_discard(tmp_path)
    run_platz("--raeumen")

    assert [c for c in calls(tmp_path, "colima") if "fstrim" in c]


def test_unbekannte_option_ist_fehler(run_platz):
    result = run_platz("--alles")

    assert result.returncode == 2
    assert "scripts/platz --raeumen" in result.stderr
