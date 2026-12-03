"""Das README-Beispiel zur Leitlinienauswahl im Bead bleibt gültig."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from ki_dev.ops.context.bead_input import GuidelineLevel
from ki_dev.ops.context.beads_reader import BeadsReadError, read_issue
from ki_dev.ops.context.guideline_levels import level_problems
from ki_dev.ops.context.guidelines_source import load_guidelines
from tests.fake_bd_command import BdScript

ROOT = Path(__file__).resolve().parents[1]
READMES = ("README.md", "README.en.md")
SOURCE = ".ki-dev/leitlinien/programmierleitlinie.de.yaml"
JSON_BLOCK = re.compile(r"^```json\n(.*?)^```$", re.M | re.S)


def _guideline_block(name: str, text: str) -> str:
    """Den einzigen json-Codeblock mit ``"guidelines"`` liefern."""
    blocks = [
        block
        for block in JSON_BLOCK.findall(text)
        if '"guidelines"' in block
    ]
    if len(blocks) != 1:
        raise ValueError(
            f'{name}: {len(blocks)} json-Blöcke mit "guidelines",'
            " erwartet ist genau einer"
        )
    return blocks[0]


def _readme_block(name: str) -> str:
    text = (ROOT / name).read_text(encoding="utf-8")
    return _guideline_block(name, text)


def _read_example(metadata, monkeypatch, tmp_path):
    bead = {
        "id": "x-1",
        "title": "T",
        "description": "D",
        "metadata": metadata,
    }
    BdScript(tmp_path, stdout=json.dumps([bead])).install(monkeypatch)
    return read_issue("x-1", tmp_path)


@pytest.mark.parametrize(
    "text",
    [
        '```json\n{"handoff": {}}\n```\n',
        '```json\n{"guidelines": 1}\n```\n' * 2,
    ],
    ids=["no-block", "two-blocks"],
)
def test_helper_rejects_missing_or_ambiguous_block(text):
    name = "SYNTHETISCH.md"
    with pytest.raises(ValueError, match=re.escape(name)):
        _guideline_block(name, text)


def test_german_and_english_example_are_identical():
    german, english = (_readme_block(name) for name in READMES)
    assert german == english


@pytest.mark.parametrize("name", READMES)
def test_real_reader_accepts_example(name, monkeypatch, tmp_path):
    metadata = json.loads(_readme_block(name))
    issue = _read_example(metadata, monkeypatch, tmp_path)
    assert issue.guideline_levels == (
        GuidelineLevel(
            "x-1", {SOURCE: (("ressourcen",), ("tests-sicherheit",))}
        ),
    )


@pytest.mark.parametrize("name", READMES)
def test_example_names_known_sections(name, monkeypatch, tmp_path):
    metadata = json.loads(_readme_block(name))
    issue = _read_example(metadata, monkeypatch, tmp_path)
    documents = load_guidelines(ROOT)
    assert level_problems(documents, issue.guideline_levels) == ()


def test_reader_rejects_text_instead_of_list(monkeypatch, tmp_path):
    metadata = json.loads(_readme_block("README.md"))
    metadata["handoff"]["guidelines"][SOURCE]["add"] = "ressourcen"
    with pytest.raises(BeadsReadError) as caught:
        _read_example(metadata, monkeypatch, tmp_path)
    message = str(caught.value)
    assert "metadata.handoff.guidelines" in message
    assert "ressourcen" not in message
