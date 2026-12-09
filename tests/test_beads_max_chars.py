"""Ablehnung zu langer Felder durch die Beads-Konfiguration des Repos.

Der Probe-Speicher erhält ``.beads/config.yaml`` unverändert; ob bd
ablehnt, entscheidet damit allein diese Datei.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
import yaml
from plumbum import local

CONFIG = Path(__file__).resolve().parents[1] / ".beads/config.yaml"
LIMITS = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))["lint"][
    "max-chars"
]


@pytest.fixture
def store(tmp_path):
    beads = tmp_path / ".beads"
    beads.mkdir(mode=0o700)
    shutil.copy(CONFIG, beads / "config.yaml")
    with local.env(
        HOME=str(tmp_path), XDG_CONFIG_HOME=str(tmp_path / ".config"),
        BEADS_DIR=str(beads), BEADS_DB="", BD_DB="",
        BD_DISABLE_METRICS="1",
    ), local.cwd(tmp_path):
        local["git"].run(["init", "--quiet"], timeout=10)
        _bd("init", "--quiet", "--prefix", "probe", "--stealth",
            "--skip-agents", "--non-interactive")
        yield


def _bd(*args: str, retcode: int | None = 0):
    return local["bd"].run(args, retcode=retcode, timeout=60)


def _issue_ids() -> list[str]:
    _, output, _ = _bd("list", "--all", "--json")
    return [issue["id"] for issue in json.loads(output)]


def test_fields_within_limits_are_accepted(store):
    _, bead, _ = _bd(
        "create", "Innerhalb der Grenzen",
        "--description", "d" * LIMITS["description"],
        "--design", "e" * LIMITS["design"],
        "--acceptance", "a" * LIMITS["acceptance_criteria"],
        "--notes", "n" * LIMITS["notes"],
        "--silent",
    )
    assert _issue_ids() == [bead.strip()]


def test_overlong_description_is_rejected(store):
    length = LIMITS["description"] + 1
    code, _, error = _bd(
        "create", "Zu lang", "--description", "d" * length,
        "--silent", retcode=None,
    )
    assert code != 0
    assert f"description: {length} chars" in error
    assert _issue_ids() == []
