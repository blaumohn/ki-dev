"""Isolierte Beads-Eingaben und Vorlaufprojekte für Step-Tests."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests.fake_bd_command import BdScript
from tests.guideline_fixtures import write_guidelines

FULL = {
    "id": "x-1",
    "title": "Titel [red]rot[/red]",
    "description": "Beschreibung",
    "design": "Design",
    "acceptance_criteria": "1. [error] AC",
    "notes": "GEHEIME NOTIZ",
    "comments": [{"text": "GEHEIMER KOMMENTAR"}],
    "metadata": {
        "handoff": {
            "source_refs": ["a.md#L1-L2", "bd:k"],
            "model_tier": "mittel",
        }
    },
}
SMOKE_CHECKS = '[{name = "smoke", argv = ["true"], timeout_s = 10}]'


@pytest.fixture(autouse=True)
def guideline_sources(tmp_path):
    # Tests mit chdir(tmp_path) brauchen gültige Leitlinienquellen.
    write_guidelines(tmp_path)


@pytest.fixture
def bd(monkeypatch, tmp_path_factory, tmp_path):
    fake = BdScript(
        tmp_path_factory.mktemp("bd"),
        stdout=json.dumps([FULL]),
        stderr="boese\n" * 30,
    )
    fake.install(monkeypatch)
    write_guidelines(tmp_path)
    monkeypatch.chdir(tmp_path)
    return fake


def write_smoke_preflight(root: Path, text: str = "") -> None:
    (root / "pyproject.toml").write_text(
        f"{text}[tool.ki-dev.handoff.preflight]\n"
        f"checks = {SMOKE_CHECKS}\n"
    )


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True
    )


def _preflight_project(
    tmp_path: Path, *, checks: str, corrections: str = "[]"
) -> Path:
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "config", "user.name", "test")
    _git(tmp_path, "config", "user.email", "test@example.invalid")
    (tmp_path / "README.md").write_text("x\n")
    _git(tmp_path, "add", "README.md")
    _git(tmp_path, "commit", "-q", "-m", "base")
    (tmp_path / "pyproject.toml").write_text(
        "[tool.ki-dev.handoff.preflight]\n"
        f"corrections = {corrections}\n"
        f"checks = {checks}\n"
    )
    return tmp_path


def _command(name: str, code: str, timeout_s: float = 5.0) -> str:
    py = json.dumps(sys.executable)
    return (
        f'{{name = "{name}", argv = [{py}, "-c", {json.dumps(code)}], '
        f"timeout_s = {timeout_s}}}"
    )


