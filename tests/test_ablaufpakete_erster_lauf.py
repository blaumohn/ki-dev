"""Ersten eigenen Lauf aus beiden Sprachfassungen prüfen."""

import json
import re
from pathlib import Path

import pytest
from plumbum import local

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(params=[
    ("de", "#### Erster eigener Lauf"),
    ("en", "## First run of your own"),
], ids=["de", "en"])
def walkthrough(request):
    language, heading = request.param
    doc = (ROOT / "docs" / f"ablaufpakete.{language}.md").read_text(
        encoding="utf-8"
    )
    return doc.split(f"\n{heading}\n", 1)[1].split("\n## ", 1)[0]


@pytest.fixture
def steps(walkthrough):
    setup, profile, start = re.findall(
        r"^```sh\n(.*?)^```$", walkthrough, re.M | re.S,
    )
    return setup, profile, start


def run_example(tmp_path, steps):
    script = tmp_path / "first-run.sh"
    script.write_text("\n".join(steps), encoding="utf-8")
    with local.env(
        TMPDIR=str(tmp_path), BEADS_DIR="", BEADS_DB="", BD_DB="",
        BEADS_DOLT_SERVER_MODE="", BEADS_DOLT_SHARED_SERVER="",
        BEADS_DOLT_PROXIED_SERVER="",
    ):
        _, stdout, _ = local["sh"].run(
            args=["-eu", script], cwd=ROOT, retcode=0, timeout=60,
        )
    return json.loads(stdout)


def test_documented_template_matches_package(walkthrough):
    template = (
        ROOT / "tests/flow_packages/kurz/templates/kurz/read.txt"
    ).read_text(encoding="utf-8")
    assert f"```text\n{template}```" in walkthrough


def test_first_run_finishes(tmp_path, steps):
    result = run_example(tmp_path, steps)
    assert result["status"] == result["state"] == "finished"


def test_first_run_reports_missing_note(tmp_path, steps):
    setup, profile, start = steps
    result = run_example(
        tmp_path, (setup, profile, "rm notiz.txt", start),
    )
    assert result["status"] != "finished"
    assert result["state"] == "count"
    assert "FileNotFoundError" in result["reason"]
    assert "notiz.txt" in result["reason"]
