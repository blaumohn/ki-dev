"""Bauquellen des Agent-Images: Fehlerpfade von Kontext und Tag."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from ki_dev.agent_image_sources import (
    TAG_PREFIX,
    image_tag,
    package_image_tag,
    source_image_tag,
)
from ki_dev.runtime_version import write_marker

REPO = Path(__file__).resolve().parents[1]
VERSION = "20261128T120000000000Z-abcdef012345"
TAG = TAG_PREFIX + "b" * 64
# Module, die agent_image_sources im installierten Paket braucht.
MODULES = (
    "__init__.py",
    "agent_image_sources.py",
    "runtime_version.py",
    "tool_versions.py",
    "config_sources.py",
)

needs_non_root = pytest.mark.skipif(
    os.geteuid() == 0,
    reason="root liest auch Verzeichnisse mit Modus 000",
)


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    root = tmp_path / "quelle"
    tool_versions = "src/ki_dev/tool-versions.json"
    files = {
        tool_versions: (REPO / tool_versions).read_text(),
        "pyproject.toml": (
            '[build-system]\nrequires = ["hatchling"]\n'
            '[project]\ndependencies = ["typer"]\n'
            '[project.optional-dependencies]\ntest = ["pytest"]\n'
        ),
        "docker/agent/Dockerfile": "FROM scratch\n",
        "docker/agent/lib/helfer.sh": "true\n",
    }
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return root


@pytest.fixture
def locked() -> Iterator[list[Path]]:
    paths: list[Path] = []
    yield paths
    for path in paths:
        path.chmod(0o755)


def _installed(
    tmp_path: Path,
    agent_image: str | None = TAG + "\n",
    marker: bool = True,
) -> tuple[Path, Path]:
    """Versionsordner mit Paket ki_dev im venv-Layout."""
    root = tmp_path / "versions" / VERSION
    package = root / "venv/lib/python3.12/site-packages/ki_dev"
    package.mkdir(parents=True)
    if marker:
        write_marker(root, "abcdef012345", False)
    if agent_image is not None:
        (root / "agent-image").write_text(agent_image)
    return root, package


def _tag_error(package: Path) -> str:
    """Meldung, mit der package_image_tag scheitert."""
    with pytest.raises(ValueError) as info:
        package_image_tag(package)
    return str(info.value)


def _cli(
    *args: str, path: Path = REPO / "src"
) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "PYTHONPATH": str(path)}
    return subprocess.run(
        [sys.executable, "-m", "ki_dev.agent_image_sources", *args],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
        check=False,
    )


def _assert_error(
    result: subprocess.CompletedProcess[str], expected: str
) -> None:
    assert result.returncode == 1
    assert result.stdout == ""
    lines = result.stderr.splitlines()
    assert len(lines) == 1, result.stderr
    assert expected in lines[0]


@needs_non_root
@pytest.mark.parametrize("command", ["tag", "context"])
def test_unreadable_agent_subdir_fails(
    tree: Path, tmp_path: Path, locked: list[Path], command: str
) -> None:
    subdir = tree / "docker/agent/lib"
    subdir.chmod(0)
    locked.append(subdir)
    dest = tmp_path / "kontext"
    dest.mkdir()
    args = [str(tree)] + ([str(dest)] if command == "context" else [])
    result = _cli(command, *args)
    _assert_error(result, "docker/agent/lib")
    assert not any(dest.iterdir())


@needs_non_root
def test_unreadable_dest_fails(
    tree: Path, tmp_path: Path, locked: list[Path]
) -> None:
    dest = tmp_path / "kontext"
    dest.mkdir()
    dest.chmod(0)
    locked.append(dest)
    _assert_error(_cli("context", str(tree), str(dest)), str(dest))


def test_checkout_tag_comes_from_its_sources() -> None:
    assert image_tag() == source_image_tag(REPO)


@pytest.mark.parametrize("content", [TAG + "\n", TAG])
def test_installed_version_reads_its_agent_image(
    tmp_path: Path, content: str
) -> None:
    _, package = _installed(tmp_path, content)
    assert package_image_tag(package) == TAG


def test_missing_agent_image_names_the_file(tmp_path: Path) -> None:
    root, package = _installed(tmp_path, agent_image=None)
    assert str(root / "agent-image") in _tag_error(package)


@pytest.mark.parametrize(
    "content",
    ["", "b" * 64, TAG.upper(), TAG + "\n\n", f" {TAG}", TAG + "0",
     "ki-dev-agent:" + "b" * 64],
)
def test_invalid_agent_image_names_the_file(
    tmp_path: Path, content: str
) -> None:
    root, package = _installed(tmp_path, content)
    message = _tag_error(package)
    assert str(root / "agent-image") in message
    assert TAG not in message


def test_invalid_marker_names_the_version(tmp_path: Path) -> None:
    root, package = _installed(tmp_path)
    (root / "runtime.json").write_text("{")
    assert str(root) in _tag_error(package)


def test_without_marker_and_sources_names_the_missing_files(
    tmp_path: Path,
) -> None:
    root, package = _installed(tmp_path, marker=False)
    message = _tag_error(package)
    assert str(root / "runtime.json") in message
    assert str(package.parent.parent / "pyproject.toml") in message


def test_checkout_without_dockerfile_names_the_root(tree: Path) -> None:
    (tree / "docker/agent/Dockerfile").unlink()
    message = _tag_error(tree / "src/ki_dev")
    assert f"{tree}: docker/agent/Dockerfile" in message


def test_image_tag_command_fails_with_one_line(tmp_path: Path) -> None:
    root, package = _installed(tmp_path, agent_image=None)
    for module in MODULES:
        shutil.copy(REPO / "src/ki_dev" / module, package)
    result = _cli("image-tag", path=package.parent)
    _assert_error(result, str(root / "agent-image"))
    assert "Traceback" not in result.stderr


def test_usage_names_image_tag() -> None:
    _assert_error(_cli("image-tag", "zuviel"), "image-tag")
