"""Versionsgebundener Image-Tag am Launcher, ohne Docker."""

import json
import os
import re
import shutil
import sys
from pathlib import Path

import pytest
from plumbum import local

from ki_dev.tool_versions import image_tag

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def checkout(tmp_path):
    repo = tmp_path / "checkout"
    shutil.copytree(ROOT / "scripts", repo / "scripts")
    package = repo / "src/ki_dev"
    package.mkdir(parents=True)
    for name in (
        "__init__.py", "tool_versions.py", "config_sources.py",
        "tool-versions.json",
    ):
        shutil.copy(ROOT / "src/ki_dev" / name, package / name)
    python = repo / ".venv/bin/python"
    python.parent.mkdir(parents=True)
    python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    python.chmod(0o755)
    return repo


def launch(repo, *, image=None):
    # Checkout-Python vorhanden; Docker wird nicht benötigt.
    environment = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(repo),
    }
    if image is not None:
        environment["KI_DEV_AGENT_IMAGE"] = image
    with local.cwd(repo):
        return local["/usr/bin/env"].run(
            args=[
                "-i",
                *[f"{k}={v}" for k, v in environment.items()],
                os.environ.get("KI_DEV_TEST_BASH", "/bin/bash"),
                str(repo / "scripts/agent-container"), "image",
            ],
            retcode=None, timeout=10,
        )


def test_image_is_stable_and_matches_runtime(checkout):
    code, output, _ = launch(checkout)
    assert code == 0
    assert re.fullmatch(r"ki-dev-agent:v-[a-f0-9]{64}\n", output)
    assert output.strip() == image_tag()
    assert launch(checkout)[:2] == (0, output)


@pytest.mark.parametrize("key", ["CODEX_VERSION", "CLAUDE_VERSION"])
def test_cli_version_changes_image(checkout, key):
    before = launch(checkout)[1]
    manifest = checkout / "src/ki_dev/tool-versions.json"
    values = json.loads(manifest.read_text())
    values[key] = "999.0.0"
    manifest.write_text(json.dumps(values))
    code, after, _ = launch(checkout)
    assert code == 0
    assert after != before


@pytest.mark.parametrize("kind", ["missing", "invalid"])
def test_unreadable_versions_fail_without_fallback(checkout, kind):
    manifest = checkout / "src/ki_dev/tool-versions.json"
    if kind == "missing":
        manifest.unlink()
    else:
        manifest.write_text("{")
    code, output, error = launch(checkout)
    assert code != 0
    assert output == ""
    assert "KI_DEV_AGENT_IMAGE" in error


def test_installed_launcher_without_sources_names_the_way_out(checkout):
    shutil.rmtree(checkout / "src")
    shutil.rmtree(checkout / ".venv")
    code, output, error = launch(checkout)
    assert code != 0
    assert output == ""
    assert "KI_DEV_AGENT_IMAGE" in error


def test_explicit_image_needs_no_python_or_sources(checkout):
    shutil.rmtree(checkout / "src")
    shutil.rmtree(checkout / ".venv")
    code, output, _ = launch(checkout, image="custom-agent:fixed")
    assert code == 0
    assert output == "custom-agent:fixed\n"
