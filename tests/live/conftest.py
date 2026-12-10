"""Opt-in und echtes Wegwerfprojekt für die Live-Tests."""

import os
import shutil
import subprocess

import pytest

from tests.guideline_fixtures import SOURCES, write_guideline_config
from tests.live import support

ROOT = support.ROOT
executor = support.executor
live_cli = support.live_cli
live_env = support.live_env
live_paths = support.live_paths
live_profile = support.live_profile


def pytest_collection_modifyitems(items):
    if os.environ.get("KI_DEV_LIVE") == "1":
        return
    for item in items:
        if item.get_closest_marker("live"):
            item.add_marker(pytest.mark.skip(
                reason="echte Agenten brauchen KI_DEV_LIVE=1"
            ))


@pytest.fixture
def live_project(live_paths, live_env, live_cli, live_task, live_files):
    """Git und bd echt; Beads vor dem Arbeits-Worktree einchecken."""
    for name in ("git", "bd"):
        if not shutil.which(name, path=live_env["PATH"]):
            pytest.skip(f"Live-Projekt braucht {name} im PATH")
    target, work = live_paths.target, live_paths.work
    target.mkdir()

    def run(*args):
        result = subprocess.run(
            args, cwd=target, env=live_env, capture_output=True,
            text=True, timeout=60,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        return result.stdout.strip()

    run("git", "init", "-q", "-b", "main")
    (target / ".gitignore").write_text(".beads.gate.lock\n")
    run("git", "add", ".gitignore")
    run("git", "commit", "-q", "-m", "Start")
    run("bd", "init", "--quiet", "--prefix", "live",
        "--skip-agents", "--skip-hooks", "--non-interactive")
    for field in ("description", "design", "acceptance_criteria",
                  "notes"):
        run("bd", "config", "set", f"lint.max-chars.{field}", "4000")
    run("bd", "config", "set", "validation.max-chars", "error")
    write_guideline_config(target)
    for source in SOURCES:
        for path in (source.path, source.document):
            destination = target / path
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / path, destination)
    bead = run(
        "bd", "create", live_task["title"],
        "--description", live_task["description"],
        "--design", live_task["design"],
        "--acceptance", live_task["acceptance"],
        "--silent",
    )
    for name, content in live_files.items():
        (target / name).write_text(content, encoding="utf-8")
    run("git", "add", ".")
    run("git", "commit", "-q", "-m", "Live-Test vorbereiten")
    assert run("git", "ls-files", ".beads")
    run("git", "worktree", "add", "-q", "-b", "arbeit", str(work))
    return bead


@pytest.fixture
def live_task():
    return {
        "title": "Datei HALLO.md mit einer Zeile anlegen",
        "description": "Nur HALLO.md mit der Zeile Hallo anlegen.",
        "design": "HALLO.md als UTF-8 mit genau Hallo und LF. "
                  "Keine Beads ändern, keine eigenen Commits "
                  "erstellen.",
        "acceptance": "1. HALLO.md enthält genau Hallo und LF.\n"
                      "2. [error] entfällt: keine Eingabe, nur eine "
                      "feste Textzeile.",
    }


@pytest.fixture
def live_files():
    """Zusätzliche Dateien im Setup-Commit, vor dem Arbeits-Worktree."""
    return {}
