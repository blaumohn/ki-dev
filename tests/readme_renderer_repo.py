"""Renderer-Eingaben in ein isoliertes Git-Repository kopieren."""

import sys
from collections.abc import Mapping
from pathlib import Path
from shutil import copy

from plumbum import local


def script_block(path: str) -> str:
    return f"<!-- readme-script: {path} -->\n<!-- /readme-script -->\n"


def copy_renderer_repo(
    root: Path, destination: Path, readmes: Mapping[str, str],
) -> Path:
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
        "scripts/readme_docs.py", "scripts/readme_zitate.py",
        *scripts, *tests,
    ):
        (destination / name).parent.mkdir(parents=True, exist_ok=True)
        copy(root / name, destination / name)
    documents = {
        "docs/beispiele/README.md": "",
        "docs/beispiele/README.en.md": "",
        **readmes,
    }
    for name, text in documents.items():
        path = destination / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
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
