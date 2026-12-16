"""Bauquellen des Agent-Images: Tag, Kontext, Abhängigkeits-Hash."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from hashlib import sha256
from pathlib import Path

import pytest

from ki_dev.agent_image_sources import (
    context_entries,
    dependency_digest,
    dependency_requirements,
    requirements_text,
    source_image_tag,
)

REPO = Path(__file__).resolve().parents[1]
TOOL_VERSIONS = "src/ki_dev/tool-versions.json"
PYPROJECT = """\
[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[project]
name = "ki-dev"
version = "0.0.1"
dependencies = ["typer>=0.12", "jsonschema>=4.21"]

[project.optional-dependencies]
test = ["pytest>=8.0"]

[tool.ruff]
line-length = 79
"""
TAG = re.compile(r"^ki-dev-agent:v-[0-9a-f]{64}$")


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    root = tmp_path / "quelle"
    _write(root, TOOL_VERSIONS, (REPO / TOOL_VERSIONS).read_text())
    _write(root, "pyproject.toml", PYPROJECT)
    _write(root, "docker/agent/Dockerfile", "FROM scratch\n")
    _write(root, "docker/agent/entrypoint.sh", "#!/bin/sh\n")
    _write(root, "docker/agent/mount.example.yaml", "repos: []\n")
    _write(root, "src/ki_dev/cli.py", "print('a')\n")
    _write(root, "README.md", "# ki-dev\n")
    _write(root, "LICENSE", "MIT\n")
    return root


def _write(root: Path, name: str, text: str) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _edit_json(root: Path, key: str, value: str) -> None:
    path = root / TOOL_VERSIONS
    values = json.loads(path.read_text())
    values[key] = value
    path.write_text(json.dumps(values))


def _replace(root: Path, name: str, old: str, new: str) -> None:
    path = root / name
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new))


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


@pytest.mark.parametrize(
    "change",
    [
        lambda root: _edit_json(root, "BD_VERSION", "9.9.9"),
        lambda root: _write(
            root, "docker/agent/Dockerfile", "FROM x\n"
        ),
        lambda root: _write(root, "docker/agent/neu.sh", "true\n"),
        lambda root: _replace(
            root, "pyproject.toml", '["hatchling"]', '["hatchling>=1"]'
        ),
        lambda root: _replace(
            root, "pyproject.toml", '"typer>=0.12"', '"typer>=0.13"'
        ),
        lambda root: _replace(
            root, "pyproject.toml", '["pytest>=8.0"]', '["pytest>=9"]'
        ),
    ],
    ids=[
        "build-arg",
        "dockerfile",
        "neue-datei",
        "build-system",
        "dependencies",
        "extra-test",
    ],
)
def test_tag_changes_with_build_source(tree: Path, change) -> None:
    before = source_image_tag(tree)
    change(tree)
    assert source_image_tag(tree) != before


@pytest.mark.parametrize(
    "change",
    [
        lambda root: _edit_json(
            root, "CLAUDE_LOW_COST_MODEL", "anderes"
        ),
        lambda root: _edit_json(
            root, "CODEX_LOW_COST_MODEL", "anderes"
        ),
        lambda root: _write(
            root, "docker/agent/mount.example.yaml", "repos: [x]\n"
        ),
        lambda root: _write(root, "src/ki_dev/cli.py", "print('b')\n"),
        lambda root: _write(root, "src/ki_dev/neu.py", "x = 1\n"),
        lambda root: _write(root, "README.md", "# anders\n"),
        lambda root: _write(root, "LICENSE", "Apache\n"),
        lambda root: _replace(
            root,
            "pyproject.toml",
            'version = "0.0.1"',
            'version = "0.1"',
        ),
        lambda root: _replace(
            root,
            "pyproject.toml",
            "line-length = 79",
            "line-length = 99",
        ),
    ],
    ids=[
        "modell-claude",
        "modell-codex",
        "mount-beispiel",
        "src",
        "src-neu",
        "readme",
        "license",
        "version",
        "tool",
    ],
)
def test_tag_ignores_other_sources(tree: Path, change) -> None:
    before = source_image_tag(tree)
    change(tree)
    assert source_image_tag(tree) == before


def test_trees_with_same_sources_share_tag(
    tree: Path, tmp_path: Path
) -> None:
    other = tmp_path / "andere"
    shutil.copytree(tree, other)
    _write(
        other, "docker/agent/__pycache__/agent_cli.cpython-312.pyc", "x"
    )
    _write(other, "docker/agent/alt.pyc", "y")
    assert TAG.match(source_image_tag(tree))
    assert source_image_tag(other) == source_image_tag(tree)


def test_dependency_digest_ignores_order(tree: Path) -> None:
    before = dependency_digest(_requirements(tree))
    _replace(
        tree,
        "pyproject.toml",
        '["typer>=0.12", "jsonschema>=4.21"]',
        '["jsonschema>=4.21", "pytest>=8.0", "typer>=0.12"]',
    )
    assert dependency_digest(_requirements(tree)) == before


def _requirements(root: Path) -> list[str]:
    return dependency_requirements(
        tomllib.loads((root / "pyproject.toml").read_text())
    )


def test_cli_context_writes_hashed_entries(
    tree: Path, tmp_path: Path
) -> None:
    _write(tree, "docker/agent/__pycache__/x.cpython-312.pyc", "x")
    dest = tmp_path / "kontext"
    dest.mkdir()
    result = _cli("context", str(tree), str(dest))
    assert result.returncode == 0, result.stderr
    written = {
        path.relative_to(dest).as_posix(): path.read_bytes()
        for path in dest.rglob("*")
        if path.is_file()
    }
    assert written == dict(context_entries(tree))
    assert sorted(written) == [
        "docker/agent/Dockerfile",
        "docker/agent/entrypoint.sh",
        "requirements.txt",
    ]
    requirements = _requirements(tree)
    assert written["requirements.txt"].decode() == requirements_text(
        requirements
    )
    assert sha256(written["requirements.txt"]).hexdigest() == (
        dependency_digest(requirements)
    )


def test_cli_tag_matches_function(tree: Path) -> None:
    result = _cli("tag", str(tree))
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"{source_image_tag(tree)}\n"


def test_cli_tag_for_real_repository() -> None:
    result = _cli("tag", str(REPO))
    assert result.returncode == 0, result.stderr
    assert TAG.match(result.stdout.strip())
    assert result.stdout.strip() == source_image_tag(REPO)


@pytest.mark.parametrize(
    ("command", "name"),
    [
        ("tag", TOOL_VERSIONS),
        ("tag", "pyproject.toml"),
        ("tag", "docker/agent/Dockerfile"),
        ("context", "pyproject.toml"),
        ("context", "docker/agent/Dockerfile"),
    ],
)
@pytest.mark.parametrize("damage", ["fehlt", "unlesbar"])
def test_cli_reports_missing_or_unreadable_source(
    tree: Path, tmp_path: Path, command: str, name: str, damage: str
) -> None:
    (tree / name).unlink()
    if damage == "unlesbar":
        (tree / name).mkdir()
    result = _run(command, tree, tmp_path)
    _assert_error(result, name)


def test_context_ignores_tool_versions(
    tree: Path, tmp_path: Path
) -> None:
    (tree / TOOL_VERSIONS).unlink()
    dest = tmp_path / "kontext"
    dest.mkdir()
    result = _cli("context", str(tree), str(dest))
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("command", ["tag", "context"])
@pytest.mark.parametrize(
    ("old", "new", "field"),
    [
        (
            'dependencies = ["typer>=0.12", "jsonschema>=4.21"]\n',
            "",
            "project.dependencies",
        ),
        (
            'dependencies = ["typer>=0.12", "jsonschema>=4.21"]',
            'dependencies = "geheim-wert"',
            "project.dependencies",
        ),
        (
            'requires = ["hatchling"]',
            'requires = ["geheim-wert", ""]',
            "build-system.requires.1",
        ),
        (
            'test = ["pytest>=8.0"]',
            'test = ["geheim-wert", 7]',
            "project.optional-dependencies.test.1",
        ),
        (
            'test = ["pytest>=8.0"]',
            'docs = ["geheim-wert"]',
            "project.optional-dependencies.test",
        ),
        (
            "[project.optional-dependencies]\n",
            "[project.geheim-wert]\n",
            "project.optional-dependencies",
        ),
    ],
    ids=[
        "fehlt",
        "kein-array",
        "leertext",
        "keine-zeichenkette",
        "extra-fehlt",
        "zwischenobjekt-fehlt",
    ],
)
def test_cli_reports_dependency_field_path(
    tree: Path,
    tmp_path: Path,
    command: str,
    old: str,
    new: str,
    field: str,
) -> None:
    _replace(tree, "pyproject.toml", old, new)
    result = _run(command, tree, tmp_path)
    _assert_error(result, f"pyproject.toml: {field}:")
    assert "geheim-wert" not in result.stderr


def test_cli_reports_invalid_toml(tree: Path, tmp_path: Path) -> None:
    _write(tree, "pyproject.toml", "[project\ngeheim-wert")
    result = _cli("tag", str(tree))
    _assert_error(result, "pyproject.toml: kein gültiges TOML")
    assert "geheim-wert" not in result.stderr


def test_cli_reports_invalid_tool_versions(tree: Path) -> None:
    _write(tree, TOOL_VERSIONS, "{geheim-wert")
    _assert_error(_cli("tag", str(tree)), TOOL_VERSIONS)


@pytest.mark.parametrize("state", ["fehlt", "nicht-leer", "datei"])
def test_cli_context_requires_empty_dest(
    tree: Path, tmp_path: Path, state: str
) -> None:
    dest = tmp_path / "kontext"
    if state == "nicht-leer":
        _write(dest, "alt.txt", "alt\n")
    elif state == "datei":
        dest.write_text("x")
    before = _snapshot(tmp_path)
    result = _cli("context", str(tree), str(dest))
    _assert_error(result, str(dest))
    assert _snapshot(tmp_path) == before


def _snapshot(base: Path) -> dict[str, bytes]:
    return {
        path.relative_to(base).as_posix(): (
            path.read_bytes() if path.is_file() else b""
        )
        for path in base.rglob("*")
    }


@pytest.mark.parametrize(
    "args", [[], ["tag"], ["context", "a"], ["bauen", "a"]]
)
def test_cli_rejects_wrong_call(args: list[str]) -> None:
    _assert_error(_cli(*args), "Aufruf:")


def _run(
    command: str, tree: Path, tmp_path: Path
) -> subprocess.CompletedProcess[str]:
    if command == "tag":
        return _cli("tag", str(tree))
    dest = tmp_path / "kontext"
    dest.mkdir()
    result = _cli("context", str(tree), str(dest))
    assert not any(dest.iterdir())
    return result


def _assert_error(
    result: subprocess.CompletedProcess[str], expected: str
) -> None:
    assert result.returncode == 1
    assert result.stdout == ""
    lines = result.stderr.splitlines()
    assert len(lines) == 1, result.stderr
    assert expected in lines[0]
    assert "Traceback" not in result.stderr
