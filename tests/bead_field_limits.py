"""Gemeinsame Prüfung der Feldgrenzen in neu angelegten Ziel-Repos."""

from pathlib import Path

import yaml
from plumbum import local

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ".beads/config.yaml"


def check_field_limits(worktree: Path, home: Path) -> None:
    expected = yaml.safe_load(
        (ROOT / CONFIG).read_text(encoding="utf-8")
    )["lint"]
    actual = yaml.safe_load(
        (worktree.parent / "app" / CONFIG).read_text(encoding="utf-8")
    ).get("lint", {})
    assert_matching_lint_settings(expected, actual)

    limit = expected["max-chars"]["design"]
    hint = expected["max-chars-hint"]["design"]
    with local.env(
        HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"),
        BEADS_DIR="", BEADS_DB="", BD_DB="",
    ):
        bd = local["bd"]
        _, bead, _ = bd.run(
            ["create", "Längenprüfung", "--type", "chore", "--design",
             "ä" * (limit + 1), "--silent"],
            cwd=worktree, retcode=0, timeout=10,
        )
        _, output, _ = bd.run(
            ["lint", bead.strip(), "--no-color"],
            cwd=worktree, retcode=1, timeout=10,
        )
    finding = f"Too long: design ({limit + 1} chars, max {limit})"
    assert finding in output
    assert hint in output


def assert_matching_lint_settings(expected: dict, actual: dict) -> None:
    for key in ("max-chars", "max-chars-hint"):
        expected_fields = expected[key]
        actual_fields = actual.get(key, {})
        fields = expected_fields.keys() | actual_fields.keys()
        for field in sorted(fields):
            source_value = expected_fields.get(field, "<fehlt>")
            target_value = actual_fields.get(field, "<fehlt>")
            assert target_value == source_value, (
                f"lint.{key}.{field}: Ziel-Repo {target_value!r}, "
                f"ki-dev {source_value!r}"
            )
