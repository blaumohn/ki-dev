"""Relative Links und Anker der öffentlichen Doku sind gültig.

Der Test erfasst Markdown-Links samt Referenzdefinitionen und
``<a href>`` in ``<pre>``-Skizzen. Für ``README*.md``, ``docs/*.md``
und ``docker/**/*.md`` prüft er Pfade und GitHub-Überschriftenanker.
In den Unterordnern von ``docs/`` prüft er alle Pfade und zusätzlich
die Anker von Zielen unter ``docker/``.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
DOCKER = ROOT / "docker"
DOCS = [
    *sorted(ROOT.glob("README*.md")),
    *sorted((ROOT / "docs").glob("*.md")),
    *sorted(DOCKER.rglob("*.md")),
]
NESTED_DOCS = sorted(
    path for path in (ROOT / "docs").rglob("*.md")
    if path.parent != ROOT / "docs"
)
LINK = re.compile(r"(?<!!)\[[^\]]*\]\(([^)\s]+)\)")
REFERENCE = re.compile(
    r"^ {0,3}\[(?!\^)[^\]\n]+\]:[ \t]*(?:\n[ \t]*)?"
    r"(?:<([^>\n]+)>|([^<\s]+))",
    re.M,
)
HREF = re.compile(r'<a href="([^"]+)">')
HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*$", re.M)
FENCE = re.compile(r"^```.*?^```", re.M | re.S)


def _slug(heading: str) -> str:
    text = heading.replace("`", "").strip().lower()
    text = "".join(ch for ch in text if ch.isalnum() or ch in " -_")
    return text.replace(" ", "-")


def _anchors(path: Path) -> set[str]:
    text = FENCE.sub("", path.read_text(encoding="utf-8"))
    return {_slug(h) for h in HEADING.findall(text)}


def _links(path: Path) -> list[str]:
    text = FENCE.sub("", path.read_text(encoding="utf-8"))
    targets = LINK.findall(text) + HREF.findall(text)
    targets.extend(
        angle or plain for angle, plain in REFERENCE.findall(text)
    )
    return [
        target
        for target in targets
        if not re.match(r"^[a-z]+:", target)
    ]


def _broken_links(doc: Path, *, check_all_anchors: bool) -> list[str]:
    broken = []
    for target in _links(doc):
        file_part, _, anchor = target.partition("#")
        resolved = (
            (doc.parent / file_part).resolve() if file_part else doc
        )
        if not resolved.exists() or (
            anchor
            and resolved.suffix == ".md"
            and (check_all_anchors or resolved.is_relative_to(DOCKER))
            and anchor not in _anchors(resolved)
        ):
            broken.append(target)
    return broken


@pytest.mark.parametrize(
    "doc", DOCS, ids=lambda p: str(p.relative_to(ROOT))
)
def test_relative_links_and_anchors_resolve(doc):
    assert _broken_links(doc, check_all_anchors=True) == []


@pytest.mark.parametrize(
    "doc", NESTED_DOCS, ids=lambda p: str(p.relative_to(ROOT))
)
def test_nested_docs_link_existing_files_and_docker_anchors(doc):
    assert _broken_links(doc, check_all_anchors=False) == []


@pytest.mark.parametrize(
    "link",
    [
        "[Seite](ziel.md#abschnitt)\n",
        "[Seite][verweis]\n\n[verweis]: ziel.md#abschnitt\n",
        '[Seite][verweis]\n\n[verweis]:\n'
        '  <ziel.md#abschnitt> "Titel"\n',
    ],
    ids=["inline", "referenz", "referenz-mit-titel"],
)
def test_link_to_deleted_page_is_reported(tmp_path, link):
    target = tmp_path / "ziel.md"
    target.write_text("# Abschnitt\n", encoding="utf-8")
    doc = tmp_path / "seite.md"
    doc.write_text(link, encoding="utf-8")
    assert _broken_links(doc, check_all_anchors=False) == []

    target.unlink()

    assert _broken_links(doc, check_all_anchors=False) == [
        "ziel.md#abschnitt"
    ]


@pytest.mark.parametrize("filename", ["README.md", "betrieb.md"])
def test_docker_link_to_deleted_anchor_is_reported(tmp_path, filename):
    path = f"docker/agent/{filename}"
    doc = tmp_path / "README.md"
    doc.write_text(f"[Seite]({path}#abschnitt)\n", encoding="utf-8")
    target = tmp_path / path
    target.parent.mkdir(parents=True)
    target.write_text("# Abschnitt\n", encoding="utf-8")
    assert _broken_links(doc, check_all_anchors=True) == []

    target.write_text("# Anderer Abschnitt\n", encoding="utf-8")

    assert _broken_links(doc, check_all_anchors=True) == [
        f"{path}#abschnitt"
    ]


@pytest.mark.parametrize(
    "doc", DOCS, ids=lambda p: str(p.relative_to(ROOT))
)
def test_docs_name_no_loop_command(doc):
    """Die Schleife ist eine Rückkante im Ablauf; den Befehl gibt es
    nicht."""
    assert "ki-dev loop" not in doc.read_text(encoding="utf-8")
