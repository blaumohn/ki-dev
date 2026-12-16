"""Bauquellen des Agent-Images: unlesbare Verzeichnisse und DEST."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]

pytestmark = pytest.mark.skipif(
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


def _cli(*args: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "PYTHONPATH": str(REPO / "src")}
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


def test_unreadable_dest_fails(
    tree: Path, tmp_path: Path, locked: list[Path]
) -> None:
    dest = tmp_path / "kontext"
    dest.mkdir()
    dest.chmod(0)
    locked.append(dest)
    _assert_error(_cli("context", str(tree), str(dest)), str(dest))
