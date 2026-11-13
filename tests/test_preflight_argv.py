"""Vorlauf-argv in pyproject.toml laufen aus dem PATH, nicht aus
``./.venv`` (im Container-Worktree gibt es kein ``./.venv``)."""

import tomllib
from pathlib import Path

PYPROJECT = Path(__file__).resolve().parents[1] / "pyproject.toml"


def test_preflight_argv_without_local_venv():
    config = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    checks = config["tool"]["ki-dev"]["handoff"]["preflight"]["checks"]
    assert checks
    for check in checks:
        assert not check["argv"][0].startswith("./.venv"), check
        assert ".venv" not in " ".join(check["argv"]), check
