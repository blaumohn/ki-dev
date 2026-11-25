"""Der Live-Lauf erhält einen für Docker sichtbaren TMPDIR."""

import re
import shutil
import sys
from pathlib import Path

import pytest
from plumbum import local

ROOT = Path(__file__).resolve().parents[1]
GUARD = Path("scripts/check-readme-live-tmpdir.py")
PROJECT_FILES = ("config.yaml", "metadata.json", "redirect")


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


@pytest.fixture
def checkout(tmp_path):
    repo = tmp_path / "ki-dev"
    (repo / ".beads").mkdir(parents=True)
    config = ".beads/config.yaml"
    shutil.copy(ROOT / config, repo / config)
    (repo / GUARD.parent).mkdir()
    shutil.copy(ROOT / GUARD, repo / GUARD)
    shutil.copy(ROOT / "Makefile", repo / "Makefile")
    (repo / ".venv").symlink_to(sys.prefix, target_is_directory=True)
    return repo


def test_readme_live_creates_and_exports_tmpdir(checkout, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    # Ein Ordner ohne Projektdateien zählt auch oberhalb des Home nicht.
    (tmp_path / ".beads").mkdir()
    code, _, err = _readme_live(checkout, home)
    assert code == 0, err

    tmpdir = Path((home / "tmpdir").read_text())
    assert tmpdir.is_dir()
    assert tmpdir.is_relative_to(home.resolve())
    assert checkout.resolve() not in tmpdir.parents
    for parent in (tmpdir, *tmpdir.parents):
        for name in PROJECT_FILES:
            assert not (parent / ".beads" / name).exists()


def test_readme_live_rejects_tmpdir_under_beads(checkout, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    alias = home / "alias"
    alias.symlink_to(checkout, target_is_directory=True)
    code, _, err = _readme_live(
        checkout, home, f"README_LIVE_TMPDIR={alias}/tmp",
    )
    assert code != 0
    assert f"Beads-Verzeichnis in {checkout.resolve()}" in err
    assert not (home / "tmpdir").exists()
    assert not (checkout / "tmp").exists()


@pytest.mark.parametrize("name", PROJECT_FILES)
def test_readme_live_rejects_home_with_project_beads(
    checkout, tmp_path, name,
):
    home = tmp_path / "home"
    beads = home / ".beads"
    beads.mkdir(parents=True)
    project_file = beads / name
    project_file.write_bytes(b"# Projektdatei\n")

    code, _, err = _readme_live(checkout, home)

    assert code != 0
    assert f"Beads-Verzeichnis in {home.resolve()}" in err
    assert "README_LIVE_TMPDIR" in err
    assert not (home / "tmpdir").exists()
    assert not (home / ".local").exists()
    assert project_file.read_bytes() == b"# Projektdatei\n"


@pytest.mark.skipif(shutil.which("bd") is None, reason="bd fehlt")
def test_stealth_init_preserves_checkout_config_and_global_beads(
    checkout, tmp_path,
):
    home = tmp_path / "home"
    home_beads = home / ".beads"
    events = home_beads / "eventsData"
    events.mkdir(parents=True)
    machine_id = home_beads / "machine-id"
    machine_id.write_bytes(b"machine\n")
    config = checkout / ".beads/config.yaml"
    before = config.read_bytes()
    code, _, err = _readme_live(checkout, home)
    assert code == 0, err

    tmpdir = Path((home / "tmpdir").read_text())
    app = tmpdir / "app"
    local["git"].run(args=["init", "-q", app], timeout=10)
    with local.cwd(app), local.env(
        HOME=str(home), BEADS_DIR="", BEADS_DB="", BD_DB="",
        BD_DISABLE_METRICS="1",
    ):
        local["bd"].run(
            args=["init", "--quiet", "--prefix", "app", "--stealth",
                  "--non-interactive"],
            timeout=30,
        )
    assert (app / ".beads/config.yaml").is_file()
    assert config.read_bytes() == before
    assert set(home_beads.iterdir()) == {machine_id, events}
    assert machine_id.read_bytes() == b"machine\n"
    assert list(events.iterdir()) == []


def _readme_live(repo, home, *args):
    fake_bin = home / "bin"
    fake_bin.mkdir()
    fake_bash = fake_bin / "bash"
    fake_bash.write_text(
        '#!/bin/sh\nprintf "%s" "$TMPDIR" > "$CAPTURE"\n'
    )
    fake_bash.chmod(0o755)
    with local.env(
        PATH=f"{fake_bin}:{local.env['PATH']}",
        HOME=str(home),
        TMPDIR=str(repo / "caller-tmp"),
        CAPTURE=str(home / "tmpdir"),
    ):
        local.env.pop("README_LIVE_TMPDIR", None)
        return local["make"].run(
            args=[
                "-s", "-C", repo, "-o", ".venv/bin/ki-dev",
                "-o", "setup-agents", "readme-live", *args,
            ],
            retcode=None,
            timeout=10,
        )
