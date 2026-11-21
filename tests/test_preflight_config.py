"""Validierung der Vorlaufkonfiguration."""

import pytest

from ki_dev.ops.checks.preflight_config import (
    PreflightConfigError,
    load_preflight_config,
)


def test_overflowing_timeout_names_entry(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        "[[tool.ki-dev.handoff.preflight.checks]]\n"
        'name = "unit"\nargv = ["true"]\n'
        f"timeout_s = {10**400}\n",
        encoding="utf-8",
    )
    with pytest.raises(
        PreflightConfigError, match="unit.*timeout_s.*endlich"
    ):
        load_preflight_config(tmp_path)
