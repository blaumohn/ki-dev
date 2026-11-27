"""make readme-accept: Laufergebnisse rendern, nach Rückfrage committen.

In einer Kopie der Renderer-Dateien mit eigenem Git-Repository; die
geänderte 3-agenten.json steht für eine neue Aufnahme aus
make readme-live.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest
from plumbum import local

from tests.readme_renderer_repo import copy_renderer_repo, script_block

ROOT = Path(__file__).resolve().parents[1]
RECORDING = "docs/beispiele/echtlauf/3-agenten.json"
COPY = ("Makefile", "src/ki_dev/tool-versions.json", RECORDING)
GIT_ENV = {
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_AUTHOR_NAME": "Test",
    "GIT_AUTHOR_EMAIL": "test@example.org",
    "GIT_COMMITTER_NAME": "Test",
    "GIT_COMMITTER_EMAIL": "test@example.org",
}


@pytest.fixture
def repo(tmp_path):
    readmes = {
        name: script_block(f"readme-scripts/{prefix}3-agenten.sh")
        for name, prefix in (("README.md", ""), ("README.en.md", "en/"))
    }
    repo = tmp_path / "repo"
    for name in COPY:
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, repo / name)
    copy_renderer_repo(ROOT, repo, readmes)
    (repo / ".venv").symlink_to(sys.prefix)
    (repo / ".gitignore").write_text(".venv\n")
    (repo / "notiz.md").write_text("Stand\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "Ausgangsstand")
    return repo


def test_yes_commits_only_results_under_the_maintenance_bead(repo):
    _new_recording(repo)
    (repo / "notiz.md").write_text("Fremde Änderung\n")

    code, out, err = _accept(repo, "j\n")

    assert code == 0, err
    assert "Übernehmen? [j/N]" in out
    assert _git(repo, "log", "-1", "--format=%s") == (
        "README-Laufergebnisse übernommen (ki-dev-ablauf-7xvx)\n"
    )
    assert set(
        _git(repo, "show", "--name-only", "--format=", "HEAD").split()
    ) == {"README.md", "README.en.md", RECORDING}
    assert _git(repo, "status", "--porcelain") == " M notiz.md\n"


@pytest.mark.parametrize("answer", ["n\n", "\n", ""])
def test_other_answers_commit_nothing(repo, answer):
    _new_recording(repo)
    head = _git(repo, "rev-parse", "HEAD")

    code, _, err = _accept(repo, answer)

    assert code != 0
    assert "readme-accept: nicht übernommen" in err
    assert _git(repo, "rev-parse", "HEAD") == head


def test_without_new_results_nothing_is_asked(repo):
    head = _git(repo, "rev-parse", "HEAD")

    code, out, err = _accept(repo, "")

    assert code == 0, err
    assert "keine Laufergebnisse zu übernehmen" in out
    assert "Übernehmen?" not in out
    assert _git(repo, "rev-parse", "HEAD") == head


def _new_recording(repo: Path) -> None:
    path = repo / RECORDING
    results = json.loads(path.read_text())
    results[0]["datum"] = "2030-01-02T03:04:05Z"
    results[0]["auszug"] = ["$ ki-dev -f implement_recheck start x"]
    text = json.dumps(results, ensure_ascii=False, indent=2)
    path.write_text(text + "\n")


def _accept(repo: Path, answer: str) -> tuple[int, str, str]:
    with local.env(**GIT_ENV):
        return (
            local["make"]["-s", "-C", repo, "readme-accept"] << answer
        ).run(retcode=None, timeout=60)


def _git(repo: Path, *args: str) -> str:
    with local.env(**GIT_ENV):
        return local["git"]("-C", repo, *args)
