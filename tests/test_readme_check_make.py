"""make readme-check: Statuszeilen auch nach gescheitertem Build (bel0).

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

from tests.readme_renderer_repo import initialize_renderer_repo

ROOT = Path(__file__).resolve().parents[1]
COPY = (
    "Makefile",
    "README.md",
    "README.en.md",
    "docs/vertiefung.de.md",
    "docs/vertiefung.en.md",
    "docs/beispiele/halt-bei-widerspruch.de.md",
    "docs/beispiele/halt-bei-widerspruch.en.md",
    "src/ki_dev/tool-versions.json",
    "scripts/render-readme.py",
    "scripts/readme_results.py", "scripts/readme_zitate.py",
    "scripts/readme_selbst.py",
    "src/ki_dev/flow/patterns/review.toml",
    "docs/beispiele/rounding/laeufe/rounding-1/history.txt",
    "docs/beispiele/rounding/laeufe/rounding-2/history.txt",
    "docs/beispiele/rounding/laeufe/rounding-1/handoff-worker.md",
    "docs/beispiele/rounding/laeufe/rounding-2/lauf.txt",
    "docs/beispiele/rounding/laeufe/rounding-1/handoff-review.md",
    "docs/beispiele/rounding/laeufe/rounding-2/handoff-worker-after-decision.md",
    "docs/beispiele/rounding/laeufe/rounding-3/history.txt",
    "docs/beispiele/echtlauf/9-entscheiden.json",
)
# Anfang einer Statuszeile (scripts/readme_results.py).
STATUS = '<p align="right"><sub>'
# build: Exit aus FAKE_BUILD_EXIT; run: legt ein Ergebnis für
# 3-auftrag.sh ab, wie der Container es in /tmp/readme-ergebnisse tut.
FAKE_CHECK = """#!/bin/sh
echo "$*" >>"$FAKE_CHECK_CALLS"
case "$1" in
  build) exit "${FAKE_BUILD_EXIT:-0}" ;;
  run) printf '%s' '[{"skript": "3-auftrag.sh", "parameter": {},
    "ergebnis": "passed", "datum": "2026-10-20T08:00:00Z"}]' \\
    >"$READMECHECK_TMP_DIR/readme-ergebnisse/3-auftrag.json" ;;
esac
"""


@pytest.fixture
def repo(tmp_path):
    repo = tmp_path / "repo"
    for name in COPY:
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, repo / name)
    shutil.copytree(ROOT / "readme-scripts", repo / "readme-scripts")
    initialize_renderer_repo(repo)
    # Das venv dieses Testlaufs: Ein Git-Worktree hat kein eigenes .venv
    # (ki-dev-ablauf-55cu), ein toter Link ließe make ein neues anlegen.
    (repo / ".venv").symlink_to(sys.prefix)
    return repo


def test_failed_build_sets_all_not_run(repo, tmp_path):
    code, _, err = _make(repo, tmp_path, FAKE_BUILD_EXIT="3")
    assert code != 0
    assert "Error 3" in err
    assert (tmp_path / "calls").read_text() == "build check\n"
    assert not (tmp_path / "prunes").exists()
    de = f"{STATUS}Im letzten Prüflauf nicht ausgeführt"
    en = f"{STATUS}Not run in the last check"
    for name, not_run in (
        ("README.md", de),
        ("README.en.md", en),
        ("docs/beispiele/halt-bei-widerspruch.de.md", de),
        ("docs/beispiele/halt-bei-widerspruch.en.md", en),
        ("docs/vertiefung.de.md", de),
        ("docs/vertiefung.en.md", en),
    ):
        statuses = _status_lines(repo / name)
        # Schritt 5 und der Kurzauszug zitieren den Echtlauf,
        # unabhängig vom Containerstatus der übrigen Befehle.
        live = next((
            key for key in statuses
            if key.endswith("/9-entscheiden.sh")
        ), None)
        if live:
            label = (
                "✓ Run with real agents" if ".en.md" in name
                else "✓ Mit echten Agenten ausgeführt"
            )
            assert statuses.pop(live).startswith(f"{STATUS}{label}")
        lines = statuses.values()
        assert lines
        assert all(line.startswith(not_run) for line in lines)


def test_run_results_set_status_lines(repo, tmp_path):
    code, _, err = _make(repo, tmp_path)
    assert code == 0, err
    assert (tmp_path / "calls").read_text().splitlines() == [
        "build check",
        "run --rm check",
    ]
    # Namenlose Vorgänger des Prüfimages, erst nach erfolgreichem Build.
    assert (tmp_path / "prunes").read_text() == "prune\n"
    lines = {
        **_status_lines(repo / "README.md"),
        **_status_lines(repo / "docs/vertiefung.de.md"),
        **_status_lines(
            repo / "docs/beispiele/halt-bei-widerspruch.de.md"
        ),
    }
    assert lines["readme-scripts/3-auftrag.sh"].startswith(
        f"{STATUS}✓ Im leeren Container ausgeführt"
    )
    assert "✓ Mit echten Agenten ausgeführt" in lines[
        "readme-scripts/9-entscheiden.sh"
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


def _make(repo, tmp_path, **env):
    check = tmp_path / "fake-check"
    check.write_text(FAKE_CHECK)
    check.chmod(0o755)
    prune = tmp_path / "fake-prune"
    prune.write_text(f"#!/bin/sh\necho prune >>{tmp_path / 'prunes'}\n")
    prune.chmod(0o755)
    with local.env(FAKE_CHECK_CALLS=str(tmp_path / "calls"), **env):
        return local["make"].run(
            args=[
                "-s", "-C", repo, "readme-check",
                f"CHECK={check}", f"IMAGE_PRUNE={prune}",
            ],
            retcode=None,
            timeout=60,
        )


def _status_lines(readme: Path) -> dict[str, str]:
    """Statuszeile je Skript: nach dem letzten bash-Block des Blocks."""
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
        status[script] = lines[close + 2]
    return status
