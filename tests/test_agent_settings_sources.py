from __future__ import annotations

import json
import shutil

from ki_dev.tool_versions import load_tool_versions
from tests.test_agent_cli import (
    REPO,
    _claude_settings,
    _codex_overlay,
    agent_cli,
)

REPO_SETTINGS = REPO / "docker" / "agent-settings"
# Ab dieser Claude-CLI-Version wirkt bashOutputMaxChars.
BASH_OUTPUT_LIMIT_SINCE = (2, 1, 261)


# --- Repository sources ---------------------------------------------


def test_repository_sources_are_valid(tmp_path):
    shutil.copytree(REPO_SETTINGS, tmp_path, dirs_exist_ok=True)
    (tmp_path / "generated").mkdir()
    dirs = agent_cli.SettingsDirs.under(tmp_path)

    claude = agent_cli.build_args("claude", [], dirs)
    codex = agent_cli.build_args("codex", ["exec"], dirs)

    policy = json.loads(
        (REPO_SETTINGS / "access" / "policy.json").read_text("utf-8")
    )
    settings = _claude_settings(claude)
    for key, value in policy["claude"]["settings"].items():
        assert settings[key] == value
    assert settings["autoMemoryEnabled"] is False
    assert (
        codex[: len(policy["codex"]["args"])] == policy["codex"]["args"]
    )
    assert _codex_overlay(codex)["features"] == {"hooks": False}


def test_old_single_file_settings_removed():
    assert not (REPO / "docker" / "claude-settings.json").exists()


def test_repository_sources_limit_bash_output(tmp_path):
    shutil.copytree(REPO_SETTINGS, tmp_path, dirs_exist_ok=True)
    (tmp_path / "generated").mkdir()
    dirs = agent_cli.SettingsDirs.under(tmp_path)

    claude = agent_cli.build_args("claude", [], dirs)
    settings = _claude_settings(claude)

    assert settings["bashOutputMaxChars"] == 8000


def test_pinned_claude_version_knows_bash_output_limit():
    version = load_tool_versions()["CLAUDE_VERSION"]

    pinned = tuple(int(part) for part in version.split("."))

    assert pinned >= BASH_OUTPUT_LIMIT_SINCE
