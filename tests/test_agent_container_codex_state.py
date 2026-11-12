"""Codex-Datenbanken im Agent-Container (ki-dev-ablauf-a9bu).

Statisch, ohne Docker: ``~/.codex`` ist ein Bind-Mount vom Host; die
SQLite-Dateien gehören in das Container-Home, nicht in diesen Mount.
"""

from __future__ import annotations

from pathlib import PurePosixPath

import yaml

from tests.test_agent_container import ROOT

COMPOSE = ROOT / "compose.yaml"


def test_codex_sqlite_home_is_not_the_shared_codex_folder():
    agent = yaml.safe_load(COMPOSE.read_text())["services"]["agent"]
    sqlite_home = PurePosixPath(
        agent["environment"]["CODEX_SQLITE_HOME"]
    )
    binds = {
        PurePosixPath(volume["target"])
        for volume in agent["volumes"]
        if isinstance(volume, dict) and volume["type"] == "bind"
    }
    home = PurePosixPath("/home/agent")

    assert sqlite_home.is_relative_to(home)
    # Kein Bind-Mount vom Host darüber, auch nicht ~/.codex selbst.
    assert not any(
        sqlite_home == target or sqlite_home.is_relative_to(target)
        for target in binds
    )
