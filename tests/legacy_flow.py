"""Altvertrag des auslaufenden Implement-Ausführers für dessen Tests."""

import tomllib
from importlib.resources import files

from ki_dev.flow.model import parse_flow


def legacy_raw():
    return tomllib.loads(
        files("ki_dev.flow_ops.implement")
        .joinpath("legacy_implement.toml").read_text(encoding="utf-8")
    )


def legacy_flow():
    return parse_flow(legacy_raw())
