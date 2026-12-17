"""Image-Tag aus den Bauquellen am Launcher, ohne Docker."""

import json
import os
import re
import shutil
import sys
from pathlib import Path

import pytest
from plumbum import local

from ki_dev.agent_image_sources import TAG_PREFIX, source_image_tag
from ki_dev.runtime_version import write_marker

ROOT = Path(__file__).resolve().parents[1]
MODULES = (
    "__init__.py", "agent_image_sources.py", "runtime_version.py",
    "tool_versions.py", "config_sources.py",
)
PYPROJECT = (
    "[build-system]\nrequires = []\n"
    '[project]\nname = "ki-dev"\ndependencies = ["plumbum"]\n'
    '[project.optional-dependencies]\ntest = ["pytest"]\n'
)


@pytest.fixture
def checkout(tmp_path):
    repo = tmp_path / "checkout"
    shutil.copytree(ROOT / "scripts", repo / "scripts")
    package = repo / "src/ki_dev"
    package.mkdir(parents=True)
    for name in (*MODULES, "tool-versions.json"):
        shutil.copy(ROOT / "src/ki_dev" / name, package / name)
    # Bauquellen: docker/agent und die drei Felder der requirements.txt.
    (repo / "docker/agent").mkdir(parents=True)
    (repo / "docker/agent/Dockerfile").write_text("FROM scratch\n")
    (repo / "pyproject.toml").write_text(PYPROJECT)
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
    assert output.strip() == source_image_tag(checkout)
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


def test_changes_outside_build_sources_keep_image(checkout):
    before = launch(checkout)[1]
    (checkout / "src/ki_dev/__init__.py").write_text("VALUE = 2\n")
    (checkout / "src/ki_dev/extra.py").write_text("VALUE = 3\n")
    (checkout / "README.md").write_text("# Anders\n")
    (checkout / "LICENSE").write_text("Andere Lizenz\n")
    assert launch(checkout)[:2] == (0, before)


def test_agent_dir_change_changes_image(checkout):
    before = launch(checkout)[1]
    (checkout / "docker/agent/entrypoint.sh").write_text("#!/bin/sh\n")
    code, after, _ = launch(checkout)
    assert code == 0
    assert after != before


def test_missing_build_source_is_named(checkout):
    (checkout / "docker/agent/Dockerfile").unlink()
    code, output, error = launch(checkout)
    assert code != 0
    assert output == ""
    assert "docker/agent/Dockerfile" in error
    assert "KI_DEV_AGENT_IMAGE" in error


@pytest.fixture
def installed(tmp_path):
    """Versionsordner wie aus setup-runtime, ohne Bauquellen."""
    root = tmp_path / "versions/20261128T120000000000Z-abcdef012345"
    shutil.copytree(
        ROOT / "scripts", root / "agent-container/scripts"
    )
    site = root / "venv/lib/python3.12/site-packages"
    (site / "ki_dev").mkdir(parents=True)
    for name in MODULES:
        shutil.copy(ROOT / "src/ki_dev" / name, site / "ki_dev")
    # Ohne -I, damit PYTHONPATH das Paket im venv vor dem der
    # Testumgebung findet.
    python = root / "venv/bin/python"
    python.parent.mkdir(parents=True)
    python.write_text(
        f'#!/bin/sh\n[ "$1" = -I ] && shift\n'
        f'PYTHONPATH="{site}" exec "{sys.executable}" "$@"\n'
    )
    python.chmod(0o755)
    write_marker(root, "abcdef012345", False)
    return root.resolve()


def test_installed_version_reads_its_agent_image(installed):
    tag = TAG_PREFIX + "c" * 64
    (installed / "agent-image").write_text(f"{tag}\n")
    code, output, _ = launch(installed / "agent-container")
    assert (code, output) == (0, f"{tag}\n")


@pytest.mark.parametrize("content", [None, "ki-dev-agent:v-kurz\n"])
def test_missing_or_invalid_agent_image_fails(installed, content):
    if content is not None:
        (installed / "agent-image").write_text(content)
    code, output, error = launch(installed / "agent-container")
    assert code != 0
    assert output == ""
    assert str(installed / "agent-image") in error
    assert "KI_DEV_AGENT_IMAGE" in error
