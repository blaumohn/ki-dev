"""README-Startblock und Aufzeichnung über make readme-live prüfen."""

import json
import shlex
import shutil
import sys
from pathlib import Path

import pytest
from plumbum import local

from tests.readme_renderer_repo import copy_renderer_repo

ROOT = Path(__file__).resolve().parents[1]
TEST = "tests/readme/test_3_agenten.sh"
BLOCK = """```bash
eval "$(examples/anlegen.sh rounding clean)"
ki-dev -f implement_recheck start "$BEAD"
```

"""
READMES = (
    ("README.md", "Beispiel mit Agenten", "", "Test"),
    ("README.en.md", "Example with agents", "en/", "test"),
)


def test_start_block_has_generated_unchecked_status(tmp_path):
    repo = copy_renderer_repo(ROOT, tmp_path / "repo")
    results = tmp_path / "empty"
    results.mkdir()
    local[sys.executable].run(
        args=[repo / "scripts/render-readme.py", "--write", results],
        retcode=0, timeout=20,
    )
    for name, heading, prefix, link in READMES:
        text = (repo / name).read_text()
        section = text.split(f"### 3. {heading}\n", 1)[1]
        script = f"readme-scripts/{prefix}3-agenten.sh"
        marker = f"<!-- readme-script: {script} -->"
        block = section.split(marker, 1)[1].split(
            "<!-- /readme-script -->", 1
        )[0]
        status = (
            "Im letzten Prüflauf nicht ausgeführt" if not prefix
            else "Not run in the last check"
        )
        assert BLOCK + status_line(status, link) in block


@pytest.mark.parametrize(
    "status, version, expected",
    [
        ("finished", "half_up", "passed"),
        ("paused_interactive", "half_up", "failed"),
        ("finished", "memorized", "failed"),
    ],
)
def test_live_result_is_recorded_and_rendered(
    tmp_path, status, version, expected,
):
    repo = copy_renderer_repo(ROOT, tmp_path / "repo")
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
        labels = (
            "✓ Mit echten Agenten ausgeführt", "✓ Run with real agents",
        )
    else:
        assert "auszug" not in entry
        labels = (
            "✗ Mit echten Agenten fehlgeschlagen",
            "✗ Failed with real agents",
        )
    for (name, _, _, link), label in zip(READMES, labels, strict=True):
        text = (repo / name).read_text()
        assert BLOCK + status_line(label, link) in text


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
