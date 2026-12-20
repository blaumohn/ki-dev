"""Ersten eigenen Lauf mit dem Paket kurz prüfen."""

import json
from pathlib import Path

from plumbum import local

ROOT = Path(__file__).resolve().parents[1]
FIRST_RUN = ROOT / "tests/fixtures/ablaufpakete/first-run.sh"


def run_example(tmp_path, *args):
    with local.env(
        TMPDIR=str(tmp_path), XDG_DATA_HOME=str(tmp_path / "data"),
        BEADS_DIR="", BEADS_DB="", BD_DB="",
        BEADS_DOLT_SERVER_MODE="", BEADS_DOLT_SHARED_SERVER="",
        BEADS_DOLT_PROXIED_SERVER="",
    ):
        _, stdout, _ = local["sh"].run(
            args=["-eu", FIRST_RUN, *args],
            cwd=ROOT, retcode=0, timeout=60,
        )
    return json.loads(stdout)


def test_first_run_finishes(tmp_path):
    result = run_example(tmp_path)
    assert result["status"] == result["state"] == "finished"


def test_first_run_reports_missing_note(tmp_path):
    result = run_example(tmp_path, "--missing-note")
    assert result["status"] != "finished"
    assert result["state"] == "count"
    assert "FileNotFoundError" in result["reason"]
    assert "notiz.txt" in result["reason"]
