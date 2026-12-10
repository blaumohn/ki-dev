"""Gemeinsame Prüfung der Feldgrenzen in neu angelegten Ziel-Repos."""

import os
import sys
from pathlib import Path

import yaml
from plumbum import local

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ".beads/config.yaml"


def path_without_pyyaml(directory: Path) -> str:
    """PATH mit einem python3 ohne site-packages vorn.

    ``-S`` statt ``-I``: ``-I`` lässt site-packages zu, wo PyYAML
    liegen kann.
    """
    directory.mkdir(parents=True, exist_ok=True)
    shim = directory / "python3"
    shim.write_text(f'#!/bin/sh\nexec "{sys.executable}" -S "$@"\n')
    shim.chmod(0o755)
    path = f"{directory}{os.pathsep}{os.environ['PATH']}"
    with local.env(PATH=path):
        python3 = local["python3"]
        python3.run(["-c", "import tomllib"], retcode=0, timeout=10)
        python3.run(["-c", "import yaml"], retcode=1, timeout=10)
    return path


def check_field_limits(worktree: Path, home: Path) -> None:
    source = yaml.safe_load((ROOT / CONFIG).read_text(encoding="utf-8"))
    expected = source["lint"]
    target = yaml.safe_load(
        (worktree.parent / "app" / CONFIG).read_text(encoding="utf-8")
    )
    assert_matching_lint_settings(expected, target.get("lint", {}))
    assert_no_foreign_settings(source, target)

    limit = expected["max-chars"]["design"]
    hint = expected["max-chars-hint"]["design"]
    with local.env(
        HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"),
        BEADS_DIR="", BEADS_DB="", BD_DB="",
    ):
        _, _, output = local["bd"].run(
            ["create", "Längenprüfung", "--type", "chore", "--design",
             "ä" * (limit + 1), "--silent"],
            cwd=worktree, retcode=1, timeout=10,
        )
    finding = f"design: {limit + 1} chars (max {limit})"
    assert finding in output
    assert hint in output


def assert_no_foreign_settings(source: dict, target: dict) -> None:
    """Aus der Quelle kommen nur der lint-Block und unter validation:
    der Schalter max-chars, sonst nichts."""
    expected = {"max-chars": source["validation"]["max-chars"]}
    assert target.get("validation") == expected
    for key in ("export.auto", "import.auto"):
        assert key not in target, f"{key} der Quelle im Ziel-Repo"
    for section in ("export", "import"):
        assert "auto" not in (target.get(section) or {}), (
            f"{section}.auto der Quelle im Ziel-Repo"
        )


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
