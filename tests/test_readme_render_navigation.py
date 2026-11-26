"""Inhaltsblock und Rücksprünge aus isolierten Überschriften prüfen."""

import sys
from pathlib import Path

import pytest
from plumbum import local

from tests.readme_renderer_repo import copy_renderer_repo

ROOT = Path(__file__).resolve().parents[1]
NAV_SAMPLE = """## {toc}

<!-- readme-inhalt -->
<!-- /readme-inhalt -->

## Vorschau

## Prüfen

### 1. Start

Text.

## Details

## Ende
"""


@pytest.fixture
def repo(tmp_path):
    return copy_renderer_repo(ROOT, tmp_path, {
        "README.md": NAV_SAMPLE.format(toc="Inhalt"),
        "README.en.md": NAV_SAMPLE.format(toc="Contents"),
    })


def _render(repo, *args):
    return local[sys.executable].run(
        args=[repo / "scripts/render-readme.py", *args],
        retcode=None, timeout=20,
    )


@pytest.mark.parametrize(
    ("name", "toc", "back"),
    [
        ("README.md", "inhalt", "↑ Zum Inhalt"),
        ("README.en.md", "contents", "↑ Back to contents"),
    ],
)
def test_contents_and_back_links_follow_the_headings(
    repo, name, toc, back
):
    readme = repo / name
    text = readme.read_text()
    heading = "### 1. Start"
    readme.write_text(
        text.replace(heading, f"### Neu `x`\n\nText.\n\n{heading}", 1)
    )
    code, _, err = _render(repo, "--check")
    assert code == 1
    assert _render(repo)[0] == 0
    rendered = readme.read_text()
    nav = f'<p align="right"><a href="#{toc}">{back}</a></p>'
    assert "\n  - [Neu `x`](#neu-x)\n" in rendered
    assert "\n  - [Neu `x`](#neu-x)\n  - [1. " in rendered
    assert f"### Neu `x`\n\nText.\n\n{nav}\n\n{heading}" in rendered
    assert _render(repo, "--check")[0] == 0


def test_hand_edit_in_contents_block_is_replaced(repo):
    readme = repo / "README.md"
    original = readme.read_text()
    readme.write_text(
        original.replace("- [Details](#details)", "- [Alt](#alt)", 1)
    )
    assert _render(repo, "--check")[0] == 1
    assert _render(repo)[0] == 0
    assert readme.read_text() == original


@pytest.mark.parametrize(
    "marker", ["<!-- readme-inhalt -->", "<!-- /readme-inhalt -->"]
)
def test_incomplete_contents_block_fails(repo, marker):
    readme = repo / "README.md"
    original = readme.read_text()
    readme.write_text(original.replace(f"{marker}\n", "", 1))
    code, _, err = _render(repo)
    assert code == 1
    assert "README.md: Inhaltsblock unvollständig oder mehrfach" in err
    assert marker not in readme.read_text()


def test_back_link_only_after_sections_without_subsections(repo):
    lines = (repo / "README.md").read_text().splitlines()
    nav = '<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>'
    headings = [
        i
        for i, line in enumerate(lines)
        if line.startswith(("## ", "### "))
    ]
    before = {
        lines[i]: nav in lines[j:i]
        for j, i in zip(headings, headings[1:], strict=False)
    }
    assert before["## Prüfen"]
    assert not before["### 1. Start"]
    assert before["## Details"]
    assert nav not in lines[headings[-1] :]  # letzter Abschnitt
