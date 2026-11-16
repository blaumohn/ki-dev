"""Der Live-Lauf erhält einen für Docker sichtbaren TMPDIR."""

import re
import shutil
from pathlib import Path

from plumbum import local

ROOT = Path(__file__).resolve().parents[1]


def test_readme_scripts_use_tmpdir_template_for_mktemp():
    calls = []
    for script in (ROOT / "readme-scripts").rglob("*.sh"):
        content = script.read_text()
        for call in re.finditer(r"\bmktemp\s+-d\b", content):
            calls.append(script)
            assert content[call.end():].startswith(
                ' "${TMPDIR:-/tmp}/ki-dev.XXXXXX"'
            ), script
    assert calls


def test_readme_live_creates_and_exports_tmpdir(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    shutil.copy(ROOT / "Makefile", repo / "Makefile")
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    fake_bash = fake_bin / "bash"
    fake_bash.write_text(
        '#!/bin/sh\nprintf "%s" "$TMPDIR" > "$CAPTURE"\n'
    )
    fake_bash.chmod(0o755)
    capture = tmp_path / "tmpdir"
    with local.env(
        PATH=f"{fake_bin}:{local.env['PATH']}",
        TMPDIR=str(tmp_path / "outside"),
        CAPTURE=str(capture),
    ):
        local["make"].run(
            args=[
                "-s", "-C", repo, "-o", ".venv/bin/ki-dev",
                "-o", "setup-agents", "readme-live",
            ],
            retcode=0,
            timeout=10,
        )
    expected = repo / ".local/var/readme-live/tmp"
    assert capture.read_text() == str(expected)
    assert expected.is_dir()
