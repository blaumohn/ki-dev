"""Lokale CLIs mit dem gemeinsamen Versionsstand vergleichen."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from plumbum import local

from ki_dev.adapter.executors.claude_cli import ClaudeCliAdapter
from ki_dev.adapter.executors.codex_cli import CodexCliAdapter
from ki_dev.tool_versions import load_tool_versions


@pytest.mark.parametrize(
    "adapter_type", [ClaudeCliAdapter, CodexCliAdapter]
)
def test_local_cli_matches_pinned_version(adapter_type):
    adapter = adapter_type()
    exe = (
        Path(__file__).resolve().parents[2]
        / ".venv/bin"
        / adapter.default_executable
    )
    if not exe.exists() and not exe.is_symlink():
        pytest.skip(f"{exe} nicht per make setup-agents installiert")
    command = local[exe]
    with local.cwd(Path(__file__).resolve().parent):
        raw = command.run(args=["--version"], retcode=0, timeout=10)[1]
    assert adapter.parse_version(raw) == adapter.cli_version_pin


@pytest.mark.parametrize(
    "adapter_type", [ClaudeCliAdapter, CodexCliAdapter]
)
@pytest.mark.parametrize(
    "local_version", ["pinned", "wrong", "missing"]
)
def test_version_check_ignores_global_cli(
    adapter_type, local_version, tmp_path, monkeypatch
):
    adapter = adapter_type()
    repo = tmp_path / "repo"
    test_dir = repo / "tests/executors"
    test_dir.mkdir(parents=True)
    monkeypatch.setattr(
        sys.modules[__name__],
        "__file__",
        str(test_dir / "test_cli_versions.py"),
    )
    global_bin = tmp_path / "global"
    global_bin.mkdir()
    marker = tmp_path / "global-called"
    _fake_cli(global_bin / adapter.default_executable, "0.0.1", marker)

    if local_version != "missing":
        bin_dir = repo / ".venv/bin"
        bin_dir.mkdir(parents=True)
        version = (
            adapter.cli_version_pin
            if local_version == "pinned"
            else "0.0.1"
        )
        _fake_cli(bin_dir / adapter.default_executable, version)

    with local.env(PATH=f"{global_bin}:/usr/bin:/bin"):
        assert Path(str(local.which(adapter.default_executable))) == (
            global_bin / adapter.default_executable
        )
        if local_version == "missing":
            with pytest.raises(
                pytest.skip.Exception,
                match="nicht per make setup-agents installiert",
            ):
                test_local_cli_matches_pinned_version(adapter_type)
        elif local_version == "wrong":
            with pytest.raises(AssertionError):
                test_local_cli_matches_pinned_version(adapter_type)
        else:
            test_local_cli_matches_pinned_version(adapter_type)
    assert not marker.exists()


def _fake_cli(path, version, marker=None):
    output = (
        f"codex-cli {version}"
        if path.name == "codex"
        else f"{version} (Claude Code)"
    )
    mark = f"touch '{marker}'\n" if marker else ""
    path.write_text(
        f"#!/bin/sh\n{mark}echo '{output}'\n", encoding="utf-8"
    )
    path.chmod(0o755)


def test_codex_low_cost_model_is_listed_for_the_pinned_version():
    """Der Modellpin des Beispielprofils steht im lokalen
    Modellkatalog derselben Codex-Version (``codex`` legt ihn nach der
    Anmeldung an)."""
    pins = load_tool_versions()
    catalog = Path.home() / ".codex/models_cache.json"
    if not catalog.is_file():
        pytest.skip("kein lokaler Codex-Modellkatalog")
    data = json.loads(catalog.read_text(encoding="utf-8"))
    if data["client_version"] != pins["CODEX_VERSION"]:
        pytest.skip("Modellkatalog einer anderen Codex-Version")
    listed = {
        model["slug"]
        for model in data["models"]
        if model["visibility"] == "list"
    }
    assert pins["CODEX_LOW_COST_MODEL"] in listed


def test_claude_low_cost_model_is_an_alias_of_the_local_catalog():
    """Der Modellpin ist ein Alias im lokalen Claude-Modellkatalog."""
    pins = load_tool_versions()
    catalogs = sorted(
        (Path.home() / ".claude/cache/model-catalog").glob("*.json")
    )
    if not catalogs:
        pytest.skip("kein lokaler Claude-Modellkatalog")
    for catalog in catalogs:
        data = json.loads(catalog.read_text(encoding="utf-8"))
        if "catalog" not in data:
            # Die CLI legt daneben signierte published-*.json ab.
            continue
        aliases = data["catalog"]["config"]["provider_alias_targets"]
        assert pins["CLAUDE_LOW_COST_MODEL"] in aliases
