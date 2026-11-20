"""Renderer-Eingaben in ein isoliertes Git-Repository kopieren."""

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
        "scripts/readme_zitate.py",
        "src/ki_dev/flow/patterns/review.toml",
        "docs/beispiele/rounding/laeufe/rounding-1/history.txt",
        "docs/beispiele/rounding/laeufe/rounding-2/history.txt",
        "docs/beispiele/rounding/laeufe/rounding-1/handoff-worker.md",
        "docs/beispiele/rounding/laeufe/rounding-3/history.txt",
        *scripts, *tests, "README.md", "README.en.md",
        "docs/vertiefung.de.md", "docs/vertiefung.en.md",
        "docs/beispiele/halt-bei-widerspruch.de.md",
        "docs/beispiele/halt-bei-widerspruch.en.md",
        "docs/beispiele/echtlauf/9-entscheiden.json",
    ):
        (destination / name).parent.mkdir(parents=True, exist_ok=True)
        copy(root / name, destination / name)
    local["git"].run(
        args=["-C", destination, "init", "-q"], retcode=0, timeout=10
    )
    return destination
