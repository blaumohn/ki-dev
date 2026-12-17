"""Jede Doku hat einen Einstieg über die README oder einen Nutzer."""

import re
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest

from tests.test_doku_links import _links

ROOT = Path(__file__).parent.parent
# Jede Ausnahme nennt den Grund für den fehlenden Einstieg.
EXCEPTIONS: dict[str, str] = {
    "docs/belege.de.md": (
        "Die Tabelle wird direkt aus Bewerbungen verlinkt; ob die"
        " README auf sie verweist, entscheidet der Mensch."
    ),
}


def _check_documentation(root: Path) -> None:
    pages = {
        path.relative_to(root).as_posix()
        for folder in ("docs", "docker")
        for path in (root / folder).rglob("*.md")
        if path.is_file()
    }
    candidates = pages - _reachable_pages(root) - EXCEPTIONS.keys()
    unreachable = candidates - _mentioned_pages(root, candidates)
    assert not unreachable, "Unerreichbare Doku:\n" + "\n".join(
        sorted(unreachable)
    )


def _reachable_pages(root: Path) -> set[str]:
    pending = [root / "README.md", root / "README.en.md"]
    visited: set[Path] = set()
    while pending:
        page = pending.pop()
        if page in visited:
            continue
        visited.add(page)
        pending.extend(_markdown_targets(root, page))
    return {path.relative_to(root).as_posix() for path in visited}


def _markdown_targets(root: Path, page: Path) -> Iterator[Path]:
    for link in _links(page):
        url = urlsplit(link)
        if url.scheme or url.netloc or not url.path:
            continue
        relative = Path(unquote(url.path))
        if relative.is_absolute() or relative.suffix != ".md":
            continue
        target = (page.parent / relative).resolve()
        if target.is_relative_to(root) and target.is_file():
            yield target


def _mentioned_pages(root: Path, candidates: set[str]) -> set[str]:
    if not candidates:
        return set()
    alternatives = "|".join(
        re.escape(name) for name in sorted(candidates)
    )
    mention = re.compile(rf"(?<![\w./-])(?:{alternatives})(?![\w./-])")
    return {
        match
        for path in _source_files(root)
        for match in mention.findall(path.read_text(encoding="utf-8"))
    }


def _source_files(root: Path) -> Iterator[Path]:
    makefile = root / "Makefile"
    if makefile.is_file():
        yield makefile
    for folder in ("src", "scripts"):
        yield from (
            path for path in (root / folder).rglob("*")
            if path.is_file() and "__pycache__" not in path.parts
        )


def test_documentation_is_reachable():
    _check_documentation(ROOT.resolve())


@pytest.fixture
def unlinked_documentation(tmp_path):
    (tmp_path / "README.md").write_text("# Start\n", encoding="utf-8")
    (tmp_path / "README.en.md").write_text("# Home\n", encoding="utf-8")
    orphan = tmp_path / "docs" / "verwaist.md"
    orphan.parent.mkdir()
    orphan.write_text("# Verwaist\n", encoding="utf-8")
    return tmp_path


def test_unreachable_page_is_reported(unlinked_documentation):
    with pytest.raises(AssertionError, match=r"docs/verwaist\.md"):
        _check_documentation(unlinked_documentation)


@pytest.mark.parametrize(
    "filename", ["src/test.py", "scripts/test", "Makefile"],
)
def test_page_with_source_reference_is_accepted(
    unlinked_documentation, filename,
):
    source = unlinked_documentation / filename
    source.parent.mkdir(exist_ok=True)
    source.write_text('DOC = "docs/verwaist.md"\n', encoding="utf-8")

    _check_documentation(unlinked_documentation)
