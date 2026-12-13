"""make readme-check: Statuszeilen auch nach gescheitertem Build (bel0)
und ein gemeinsamer Cache-Ort für alle Klone (kkdu).

Fake-CHECK statt docker compose, in einer Kopie der README-Dateien; den
echten Lauf deckt make readme-check auf dem Host ab.
"""

from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

import pytest
import yaml
from plumbum import local

from tests.readme_renderer_repo import copy_renderer_repo, script_block

ROOT = Path(__file__).resolve().parents[1]
COPY = (
    "Makefile",
    "src/ki_dev/tool-versions.json",
    "docs/beispiele/echtlauf/3-agenten.json",
)
# Anfang einer Statuszeile (scripts/readme_results.py).
STATUS = '<p align="right"><sub>'
# build: Exit aus FAKE_BUILD_EXIT; run: legt ein Ergebnis für
# 1-setup.sh ab, wie der Container es in /tmp/readme-ergebnisse tut.
FAKE_CHECK = """#!/bin/sh
echo "$*" >>"$FAKE_CHECK_CALLS"
echo "$READMECHECK_CACHE_DIR" >"$FAKE_CHECK_CACHE"
case "$1" in
  build) exit "${FAKE_BUILD_EXIT:-0}" ;;
  run) printf '%s' '[{"skript": "1-setup.sh", "parameter": {},
    "ergebnis": "passed", "datum": "2026-10-20T08:00:00Z"}]' \\
    >"$READMECHECK_TMP_DIR/readme-ergebnisse/1-setup.json" ;;
esac
"""


@pytest.fixture
def repo(tmp_path):
    return _copy_repo(tmp_path / "repo")


def _copy_repo(target: Path) -> Path:
    readmes = {
        name: "\n".join(
            script_block(f"readme-scripts/{prefix}{script}.sh")
            for script in ("1-setup", "3-agenten", "8-demo")
        )
        for name, prefix in (("README.md", ""), ("README.en.md", "en/"))
    }
    repo = copy_renderer_repo(ROOT, target, readmes)
    for name in COPY:
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, repo / name)
    # Das venv dieses Testlaufs: Ein Git-Worktree hat kein eigenes .venv
    # (ki-dev-ablauf-55cu), ein toter Link ließe make ein neues anlegen.
    (repo / ".venv").symlink_to(sys.prefix)
    return repo


def test_failed_build_preserves_live_and_sets_other_blocks_not_run(
    repo, tmp_path,
):
    code, _, err = _make(repo, tmp_path, FAKE_BUILD_EXIT="3")
    assert code != 0
    assert "Error 3" in err
    assert (tmp_path / "calls").read_text() == "build check\n"
    assert not (tmp_path / "prunes").exists()
    de = f"{STATUS}Im letzten Prüflauf nicht ausgeführt"
    en = f"{STATUS}Not run in the last check"
    for name, live_script, not_run, label in (
        ("README.md", "readme-scripts/3-agenten.sh", de,
         "Ausgabe vom "),
        ("README.en.md", "readme-scripts/en/3-agenten.sh", en,
         "Output of "),
    ):
        statuses = _status_lines(repo / name)
        assert statuses.pop(live_script).startswith(f"{STATUS}{label}")
        assert len(statuses) == 2
        for line in statuses.values():
            assert line.startswith(not_run)


def test_run_results_set_status_lines(repo, tmp_path):
    code, _, err = _make(repo, tmp_path)
    assert code == 0, err
    assert (tmp_path / "calls").read_text().splitlines() == [
        "build check",
        "run --rm check",
    ]
    # Namenlose Vorgänger des Prüfimages, erst nach erfolgreichem Build.
    assert (tmp_path / "prunes").read_text() == "prune\n"
    lines = _status_lines(repo / "README.md")
    assert lines["readme-scripts/1-setup.sh"].startswith(
        f"{STATUS}✓ Im leeren Container ausgeführt"
    )
    assert "Ausgabe vom " in lines[
        "readme-scripts/3-agenten.sh"
    ]
    not_run = [line for line in lines.values() if "nicht aus" in line]
    assert len(not_run) == len(lines) - 2


def test_readme_check_workdirs_are_outside_the_mounted_checkout():
    compose_file = ROOT / "compose.readme-check.yaml"
    compose = yaml.safe_load(compose_file.read_text())
    service = compose["services"]["check"]
    checkout = Path(service["command"][1]).parents[2]
    assert f".:{checkout}:ro" in service["volumes"]
    for name in ("TMPDIR", "READMECHECK_WORK_BASE"):
        workdir = Path(service["environment"][name])
        assert workdir.is_absolute()
        assert not workdir.is_relative_to(checkout)
        assert not checkout.is_relative_to(workdir)


def test_two_clones_share_one_cache_outside_both(repo, tmp_path):
    other = _copy_repo(tmp_path / "other")
    caches = []
    for checkout in (repo, other):
        code, _, err = _make(checkout, tmp_path)
        assert code == 0, err
        caches.append(_reported_cache(tmp_path))
    assert caches[0] == caches[1]
    assert caches[0] == tmp_path / "home/.cache/agent-container"
    assert caches[0].is_dir()
    for checkout in (repo, other):
        assert not caches[0].is_relative_to(checkout)


@pytest.mark.parametrize("xdg", [None, "", "xdg-cache"])
def test_cache_dir_follows_the_agent_container_rule(
    repo, tmp_path, xdg,
):
    env = {} if xdg is None else {
        "XDG_CACHE_HOME": str(tmp_path / xdg) if xdg else "",
    }
    code, _, err = _make(repo, tmp_path, **env)
    assert code == 0, err
    expected = _agent_container_cache(tmp_path, env)
    assert _reported_cache(tmp_path) == expected


def test_cache_dir_given_at_call_wins(repo, tmp_path):
    chosen = tmp_path / "eigener-cache"
    code, _, err = _make(
        repo, tmp_path, make_args=[f"READMECHECK_CACHE_DIR={chosen}"],
    )
    assert code == 0, err
    assert _reported_cache(tmp_path) == chosen
    assert chosen.is_dir()


def test_cache_dir_not_creatable_names_the_path(repo, tmp_path):
    # Eine Datei als Elternteil: auch als root nicht anlegbar.
    blocker = tmp_path / "keine-ordner"
    blocker.write_text("")
    chosen = blocker / "cache"
    code, _, err = _make(
        repo, tmp_path, make_args=[f"READMECHECK_CACHE_DIR={chosen}"],
    )
    assert code != 0
    assert f"Cache-Ordner {chosen} nicht anlegbar" in err
    assert not (tmp_path / "calls").exists()


def _reported_cache(tmp_path) -> Path:
    return Path((tmp_path / "cache-dir").read_text().strip())


def _agent_container_cache(tmp_path, env) -> Path:
    """cache_dir nach der Zeile in scripts/agent-container, unter
    demselben HOME und XDG_CACHE_HOME wie der make-Lauf."""
    script = (ROOT / "scripts/agent-container").read_text()
    line = re.search(
        r'^\s*(cache_dir="[^"\n]+")$', script, re.MULTILINE,
    )
    assert line, "cache_dir fehlt in scripts/agent-container"
    with local.env(HOME=str(tmp_path / "home"), **env):
        if "XDG_CACHE_HOME" not in env:
            local.env.pop("XDG_CACHE_HOME", None)
        out = local["bash"](
            "-c", f'{line[1]}; printf %s "$cache_dir"', timeout=10,
        )
    return Path(out)


def _make(repo, tmp_path, make_args=(), **env):
    """make readme-check mit Fake-CHECK. HOME liegt in tmp_path, damit
    kein Test in den echten Cache schreibt; XDG_CACHE_HOME nur, wenn
    übergeben."""
    check = tmp_path / "fake-check"
    check.write_text(FAKE_CHECK)
    check.chmod(0o755)
    prune = tmp_path / "fake-prune"
    prune.write_text(f"#!/bin/sh\necho prune >>{tmp_path / 'prunes'}\n")
    prune.chmod(0o755)
    with local.env(
        FAKE_CHECK_CALLS=str(tmp_path / "calls"),
        FAKE_CHECK_CACHE=str(tmp_path / "cache-dir"),
        HOME=str(tmp_path / "home"),
        **env,
    ):
        if "XDG_CACHE_HOME" not in env:
            local.env.pop("XDG_CACHE_HOME", None)
        return local["make"].run(
            args=[
                "-s", "-C", repo, "readme-check",
                f"CHECK={check}", f"IMAGE_PRUNE={prune}", *make_args,
            ],
            retcode=None,
            timeout=60,
        )


def _status_lines(readme: Path) -> dict[str, str]:
    """Statuszeile je Skript: erste nach dem letzten bash-Block, auch
    unter einer aufgenommenen Ausgabe."""
    blocks = re.findall(
        r"^<!-- readme-script: (\S+) -->\n"
        r"(.*?)^<!-- /readme-script -->",
        readme.read_text(),
        re.MULTILINE | re.DOTALL,
    )
    status = {}
    for script, body in blocks:
        lines = body.splitlines()
        opening = len(lines) - 1 - lines[::-1].index("```bash")
        close = lines.index("```", opening + 1)
        status[script] = next(
            line for line in lines[close + 1 :]
            if line.startswith(STATUS)
        )
    return status
