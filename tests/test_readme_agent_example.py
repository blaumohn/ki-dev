"""README-Startblock und Aufzeichnung über make readme-live prüfen."""

import json
import shlex
import shutil
import sys
from pathlib import Path

import pytest
from plumbum import local

from tests.readme_renderer_repo import copy_renderer_repo, script_block

ROOT = Path(__file__).resolve().parents[1]
TEST = "tests/readme/test_3_agenten.sh"
READMES = (
    ("README.md", "readme-scripts/3-agenten.sh", "Test"),
    ("README.en.md", "readme-scripts/en/3-agenten.sh", "test"),
)


@pytest.fixture
def repo(tmp_path):
    return copy_renderer_repo(ROOT, tmp_path / "repo", {
        name: script_block(script) for name, script, _ in READMES
    })


def test_start_block_has_generated_unchecked_status(repo, tmp_path):
    results = tmp_path / "empty"
    results.mkdir()
    local[sys.executable].run(
        args=[repo / "scripts/render-readme.py", "--write", results],
        retcode=0, timeout=20,
    )
    for (name, _, link), status in zip(READMES, (
        "Im letzten Prüflauf nicht ausgeführt",
        "Not run in the last check",
    ), strict=True):
        text = (repo / name).read_text()
        assert "\n```\n\n" + status_line(status, link) in text


@pytest.mark.parametrize(
    "status, version, expected",
    [
        ("finished", "half_up", "passed"),
        ("paused_interactive", "half_up", "failed"),
        ("finished", "memorized", "failed"),
    ],
)
def test_live_result_is_recorded_and_rendered(
    repo, tmp_path, status, version, expected,
):
    for name in (
        "Makefile", "scripts/live-env.sh", "tests/readme/lib.sh",
        "scripts/check-readme-live-tmpdir.py",
        "examples/rounding/recheck_cases.py",
    ):
        target = repo / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, target)
    (repo / ".venv").symlink_to(sys.prefix)
    work = prepare_worktree(tmp_path, version)
    install_stubs(repo, tmp_path, work)

    live = repo / "docs/beispiele/echtlauf"
    live.mkdir(parents=True)
    result_path = live / "3-agenten.json"
    result_path.write_text(json.dumps([{
        "skript": "3-agenten.sh", "parameter": {},
        "ergebnis": "passed", "datum": "2026-11-20T12:00:00Z",
    }]))
    path = ":".join((
        str(tmp_path / "bin"),
        str(repo / ".venv/bin"),
        local.env["PATH"],
    ))
    with local.env(PATH=path, RUN_STATUS=status):
        code, _, err = local["make"].run(
            args=[
                "-s", "-C", repo, "-o", ".venv/bin/ki-dev",
                "-o", "setup-agents", "readme-live",
                f"README_LIVE_TMPDIR={tmp_path / 'live-tmp'}",
            ],
            retcode=None, timeout=20,
        )
    assert (code == 0) == (expected == "passed"), err
    assert (live / "9-ergebnis.json").is_file()
    (entry,) = json.loads(result_path.read_text())
    assert entry["ergebnis"] == expected
    if expected == "passed":
        excerpt = json.loads("\n".join(entry["auszug"]))
        assert excerpt == {"status": status}
        # Herkunft der Ausgabe: Stand des Klons und Agenten des Profils.
        head = local["git"]("-C", repo, "rev-parse", "--short", "HEAD")
        assert entry["stand"] == head.strip()
        assert entry["agenten"] == {
            "worker": "claude haiku", "review": "claude sonnet",
        }
        year, month, day = entry["datum"][:10].split("-")
        origin = (
            f" · ki-dev {entry['stand']}"
            " · worker: claude haiku · review: claude sonnet"
        )
        labels = (
            f"Ausgabe vom {day}.{month}.{year}{origin}",
            f"Output of {year}-{month}-{day}{origin}",
        )
    else:
        assert "auszug" not in entry
        labels = (
            "✗ Mit echten Agenten fehlgeschlagen",
            "✗ Failed with real agents",
        )
    for (name, _, link), label in zip(READMES, labels, strict=True):
        text = (repo / name).read_text()
        assert "\n```\n\n" + status_line(label, link) in text


def status_line(label, link):
    return (
        f'<p align="right"><sub>{label} · '
        f'<a href="{TEST}">{link}</a></sub></p>'
    )


def prepare_worktree(tmp_path, version):
    app, work = tmp_path / "app", tmp_path / "app-work"
    app.mkdir()
    versions = ROOT / "examples/rounding/versions"
    shutil.copy(versions / f"{version}.py", app / "rounding.py")
    git = local["git"]["-C", app]
    for args in (
        ["init", "-q", "-b", "main"],
        ["add", "rounding.py"],
        ["-c", "user.name=Test", "-c", "user.email=test@example.org",
         "-c", "commit.gpgsign=false", "commit", "-qm",
         "Ausgangsstand"],
        ["worktree", "add", "-q", "-b", "work", work],
    ):
        git.run(args=args, retcode=0, timeout=10)
    # Auch bei falschem main steht die richtige Lösung im Arbeitsbaum.
    shutil.copy(versions / "half_up.py", work / "rounding.py")
    profiles = work / ".ki-dev/profiles"
    profiles.mkdir(parents=True)
    (profiles / "default.toml").write_text(
        '[worker]\nexecutor = "claude"\nmodel = "haiku"\n\n'
        '[review]\nexecutor = "claude"\nmodel = "sonnet"\n'
    )
    return work


def install_stubs(repo, tmp_path, work):
    (tmp_path / "bin").mkdir()
    cd_work = shlex.quote(f"cd {shlex.quote(str(work))}")
    for path, body in (
        (repo / "examples/anlegen.sh",
         'test "$*" = "rounding clean" || exit 2\n'
         f"printf '%s\\n' {cd_work}\n"
         "printf 'BEAD=app-example\\n'\n"),
        (tmp_path / "bin/ki-dev",
         'test "$*" = "-f implement_recheck start app-example" '
         '|| exit 2\n'
         'printf \'{\\n  "status": "%s"\\n}\\n\' "$RUN_STATUS"\n'),
        (repo / "tests/readme/test_9_ergebnis.sh",
         '. "$(dirname "$0")/lib.sh"\nreadme_result passed\n'),
    ):
        path.write_text("#!/bin/sh\n" + body)
        path.chmod(0o755)
