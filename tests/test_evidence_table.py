"""Die Anker der Belegtabelle ``docs/belege.de.md`` lösen am Stand auf.

Ein Beleg zählt nur in vier Formen: Code mit Zeilenbereich
(``datei#La-Lb``, keine Markdown-Datei), Test (Linktext
``datei.py::name``), Commit (Link auf ``github.com/blaumohn/ki-dev``)
und Überschrift (``README*.md`` oder ``docs/**/*.md`` mit Anker). Ob
der Überschriftenanker existiert, prüft ``tests/test_doku_links.py``.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

from plumbum import local

ROOT = Path(__file__).parent.parent
DOC = ROOT / "docs/belege.de.md"
COMMIT_URL = "https://github.com/blaumohn/ki-dev/commit/"
GIT_TIMEOUT_S = 30
LINK = re.compile(r"(?<!!)\[([^\]]*)\]\(([^)\s]+)\)")
ROW = re.compile(r"^\|\s*(\d+)\s*\|(.*)\|\s*$", re.M)
LINE_RANGE = re.compile(r"^L(\d+)-L(\d+)$")
COMMIT = re.compile(rf"^{re.escape(COMMIT_URL)}([0-9a-f]{{40}})$")
TEST_LABEL = re.compile(r"^\S+\.py::(\w+)$")
LOCAL_PATH = re.compile(r"\.local/")


def evidence_findings(doc: Path, root: Path) -> list[str]:
    """Befunde der Belegtabelle ``doc`` im Repository ``root``."""
    text = doc.read_text(encoding="utf-8")
    findings = _forbidden_paths(text, root)
    for number, cells in ROW.findall(text):
        anchors = 0
        for label, target in LINK.findall(cells):
            is_anchor, problems = _check_link(label, target, doc, root)
            anchors += is_anchor
            findings.extend(problems)
        if not anchors:
            findings.append(f"Zeile {number}: kein Anker")
    return findings


def _forbidden_paths(text: str, root: Path) -> list[str]:
    patterns = [LOCAL_PATH, *_transcript_patterns(root)]
    return [
        f"verbotener Pfad: {match.group(0)}"
        for pattern in patterns
        for match in pattern.finditer(text)
    ]


def _transcript_patterns(root: Path) -> list[re.Pattern[str]]:
    """Transkriptmuster aus der Regeltabelle von source_citations."""
    with (root / "pyproject.toml").open("rb") as handle:
        tool = tomllib.load(handle)["tool"]["ki-dev"]
    table = tool["source_citations"]
    return [
        re.compile(rule["pattern"])
        for rule in table["outdated"]
        if rule["name"].startswith("transkript")
    ]


def _check_link(
    label: str, target: str, doc: Path, root: Path
) -> tuple[bool, list[str]]:
    """Ordnet einen Link einer Ankerform zu und prüft ihn."""
    if commit := COMMIT.match(target):
        return True, _commit_problems(commit.group(1), target, root)
    if re.match(r"^[a-z]+:", target):
        return False, []
    file_part, _, anchor = target.partition("#")
    path = (doc.parent / file_part).resolve()
    if test := TEST_LABEL.match(label):
        return True, _test_problems(path, test.group(1), label)
    if lines := LINE_RANGE.match(anchor):
        return True, _range_problems(path, lines, target)
    if anchor:
        return True, _heading_problems(path, target, root)
    return False, []


def _commit_problems(sha: str, target: str, root: Path) -> list[str]:
    git = local["git"].with_cwd(root)
    exists, _, _ = git["cat-file", "-e", f"{sha}^{{commit}}"].run(
        retcode=(0, 128), timeout=GIT_TIMEOUT_S
    )
    if exists != 0:
        return [f"kein Commit: {target}"]
    is_ancestor = git["merge-base", "--is-ancestor", sha, "HEAD"]
    ancestor, _, _ = is_ancestor.run(
        retcode=(0, 1), timeout=GIT_TIMEOUT_S
    )
    if ancestor != 0:
        return [f"kein Vorfahre von HEAD: {target}"]
    return []


def _test_problems(path: Path, name: str, label: str) -> list[str]:
    if not path.is_file():
        return [f"Testdatei fehlt: {label}"]
    text = path.read_text(encoding="utf-8")
    if not re.search(rf"^\s*(?:async\s+)?def {name}\b", text, re.M):
        return [f"Test nicht definiert: {label}"]
    return []


def _range_problems(
    path: Path, lines: re.Match[str], target: str
) -> list[str]:
    if not path.is_file() or path.suffix == ".md":
        return [f"Zeilenbereich ohne Datei außer Markdown: {target}"]
    first, last = int(lines.group(1)), int(lines.group(2))
    count = len(path.read_text(encoding="utf-8").splitlines())
    if not 1 <= first <= last <= count:
        return [f"Zeilenbereich außerhalb von 1-{count}: {target}"]
    return []


def _heading_problems(path: Path, target: str, root: Path) -> list[str]:
    readme = path.parent == root and path.name.startswith("README")
    in_docs = path.is_relative_to(root / "docs")
    if not path.is_file() or path.suffix != ".md" or not (
        readme or in_docs
    ):
        return [f"Überschrift ohne Markdown-Datei im Repo: {target}"]
    return []


def test_evidence_table_anchors_resolve():
    assert evidence_findings(DOC, ROOT) == []


def _table(tmp_path: Path, beleg: str) -> Path:
    (tmp_path / "pyproject.toml").write_text(
        (ROOT / "pyproject.toml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    doc = tmp_path / "docs/belege.de.md"
    doc.parent.mkdir(exist_ok=True)
    doc.write_text(
        "| # | Behauptung | Beleg | Stärke |\n|---|---|---|---|\n"
        f"| 1 | Aussage | {beleg} | stark |\n",
        encoding="utf-8",
    )
    return doc


def test_line_range_beyond_end_of_file_is_reported(tmp_path):
    (tmp_path / "ablauf.toml").write_text("a = 1\nb = 2\n")
    doc = _table(tmp_path, "[ablauf.toml](../ablauf.toml#L1-L2)")
    assert evidence_findings(doc, tmp_path) == []

    doc = _table(tmp_path, "[ablauf.toml](../ablauf.toml#L2-L3)")

    assert evidence_findings(doc, tmp_path) == [
        "Zeilenbereich außerhalb von 1-2: ../ablauf.toml#L2-L3"
    ]


def test_range_on_markdown_does_not_count_as_code_anchor(tmp_path):
    (tmp_path / "README.md").write_text("# Titel\n")
    doc = _table(tmp_path, "[README](../README.md#L1-L1)")

    assert evidence_findings(doc, tmp_path) == [
        "Zeilenbereich ohne Datei außer Markdown: ../README.md#L1-L1"
    ]


def test_undefined_test_name_is_reported(tmp_path):
    (tmp_path / "test_x.py").write_text(
        "class TestX:\n    def test_y(self):\n        pass\n"
    )
    doc = _table(tmp_path, "[test_x.py::test_y](../test_x.py)")
    assert evidence_findings(doc, tmp_path) == []

    doc = _table(tmp_path, "[test_x.py::test_z](../test_x.py)")

    assert evidence_findings(doc, tmp_path) == [
        "Test nicht definiert: test_x.py::test_z"
    ]


def _git(root: Path, *args: str) -> str:
    identity = (
        "-c", "user.name=Test", "-c", "user.email=t@example.invalid"
    )
    return local["git"].with_cwd(root)[(*identity, *args)](
        timeout=GIT_TIMEOUT_S
    ).strip()


def test_commit_that_is_no_ancestor_of_head_is_reported(tmp_path):
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "commit", "-q", "--allow-empty", "-m", "a")
    ancestor = _git(tmp_path, "rev-parse", "HEAD")
    _git(tmp_path, "switch", "-q", "-c", "seite")
    _git(tmp_path, "commit", "-q", "--allow-empty", "-m", "b")
    side = _git(tmp_path, "rev-parse", "HEAD")
    _git(tmp_path, "switch", "-q", "main")
    doc = _table(tmp_path, f"[a]({COMMIT_URL}{ancestor})")
    assert evidence_findings(doc, tmp_path) == []

    missing = "0" * 40
    doc = _table(
        tmp_path, f"[b]({COMMIT_URL}{side}); [c]({COMMIT_URL}{missing})"
    )

    assert evidence_findings(doc, tmp_path) == [
        f"kein Vorfahre von HEAD: {COMMIT_URL}{side}",
        f"kein Commit: {COMMIT_URL}{missing}",
    ]


def test_row_without_anchor_is_reported_with_its_number(tmp_path):
    doc = _table(tmp_path, "[Seite](https://example.invalid/) und Text")

    assert evidence_findings(doc, tmp_path) == ["Zeile 1: kein Anker"]


def test_heading_link_outside_markdown_docs_is_reported(tmp_path):
    (tmp_path / "notiz.txt").write_text("Titel\n")
    (tmp_path / "README.md").write_text("# Titel\n")
    doc = _table(tmp_path, "[README](../README.md#titel)")
    assert evidence_findings(doc, tmp_path) == []

    doc = _table(tmp_path, "[Notiz](../notiz.txt#titel)")

    assert evidence_findings(doc, tmp_path) == [
        "Überschrift ohne Markdown-Datei im Repo: ../notiz.txt#titel"
    ]


def test_local_and_transcript_paths_are_reported(tmp_path):
    doc = _table(
        tmp_path,
        "[README](../README.md#titel) .local/BELEGE.md "
        "261102T10_claude_e15f0082.jsonl",
    )
    (tmp_path / "README.md").write_text("# Titel\n")

    assert evidence_findings(doc, tmp_path) == [
        "verbotener Pfad: .local/",
        "verbotener Pfad: 261102T10_claude_e15f0082",
    ]
