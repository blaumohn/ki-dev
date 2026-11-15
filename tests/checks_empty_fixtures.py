"""Git-Projekt mit Vorlauf; Laufartefakte sind keine Nutzänderung."""

import subprocess
from pathlib import Path

from tests.guideline_fixtures import write_guidelines
from tests.step_cli_fixtures import _command, _preflight_project


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True, capture_output=True, text=True,
    ).stdout.strip()


def commit_project(repo: Path) -> str:
    git(repo, "init", "-q")
    git(repo, "config", "user.name", "test")
    git(repo, "config", "user.email", "test@example.invalid")
    (repo / ".gitignore").write_text(".local/\n*.json\nchecked\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "base")
    return git(repo, "rev-parse", "HEAD")


def project(repo: Path, *, corrections: str = "[]") -> str:
    _preflight_project(
        repo,
        corrections=corrections,
        checks="[" + _command(
            "tests", "from pathlib import Path; "
            "Path('checked').write_text('yes')"
        ) + "]",
    )
    write_guidelines(repo)
    (repo / "result.txt").write_text("base\n")
    return commit_project(repo)
