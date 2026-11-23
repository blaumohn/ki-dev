"""Renderer-Eingaben in ein isoliertes Git-Repository kopieren."""

import sys
from pathlib import Path
from shutil import copy

from plumbum import local


def copy_renderer_repo(root: Path, destination: Path) -> Path:
    scripts = (
        path.relative_to(root)
        for path in (root / "readme-scripts").rglob("*.sh")
    )
    tests = (
        path.relative_to(root)
        for path in (root / "tests/readme").glob("test_*")
    )
    for name in (
        "scripts/render-readme.py", "scripts/readme_results.py",
        "scripts/readme_zitate.py", "scripts/readme_selbst.py",
        "src/ki_dev/flow/patterns/review.toml",
        "docs/beispiele/rounding/laeufe/rounding-1/history.txt",
        "docs/beispiele/rounding/laeufe/rounding-2/history.txt",
        "docs/beispiele/rounding/laeufe/rounding-1/handoff-worker.md",
        "docs/beispiele/rounding/laeufe/rounding-2/lauf.txt",
        "docs/beispiele/rounding/laeufe/rounding-1/handoff-review.md",
        "docs/beispiele/rounding/laeufe/rounding-2/handoff-worker-after-decision.md",
        "docs/beispiele/rounding/laeufe/rounding-3/history.txt",
        *scripts, *tests, "README.md", "README.en.md",
        "docs/vertiefung.de.md", "docs/vertiefung.en.md",
        "docs/beispiele/halt-bei-widerspruch.de.md",
        "docs/beispiele/halt-bei-widerspruch.en.md",
        "docs/beispiele/echtlauf/9-entscheiden.json",
    ):
        (destination / name).parent.mkdir(parents=True, exist_ok=True)
        copy(root / name, destination / name)
    initialize_renderer_repo(destination)
    code, _, err = local[sys.executable].run(
        args=[destination / "scripts/render-readme.py"],
        retcode=None, timeout=20,
    )
    assert code == 0, err
    return destination


def initialize_renderer_repo(destination: Path) -> None:
    for args in (
        ["init", "-q"],
        ["-c", "user.name=Test", "-c", "user.email=test@example.org",
         "-c", "commit.gpgsign=false", "commit", "--allow-empty",
         "-qm", "Teststand"],
    ):
        local["git"].run(
            args=["-C", destination, *args], retcode=0, timeout=10,
        )
