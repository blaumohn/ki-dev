"""README und Beispielseite als DE/EN-Paare prüfen.

Jede Sprache verwendet ihr Skriptverzeichnis. Testlinks gehen vom
jeweiligen Dokumentort zum Testpfad ab Repo-Wurzel.
"""

from __future__ import annotations

import html
import re
from collections import defaultdict
from os.path import relpath
from pathlib import Path

SCRIPT_DIRS = {
    "de": Path("readme-scripts"),
    "en": Path("readme-scripts/en"),
}
DOCUMENT_PAIRS = (
    {"de": "README.md", "en": "README.en.md"},
    {
        "de": "docs/beispiele/README.md",
        "en": "docs/beispiele/README.en.md",
    },
)
DOCUMENTS = {
    document: language
    for pair in DOCUMENT_PAIRS
    for language, document in pair.items()
}
BLOCK = re.compile(
    r"^<!-- readme-script: (\S+) -->\n.*?^<!-- /readme-script -->$",
    re.MULTILINE | re.DOTALL,
)
TESTS_DIR = Path("tests/readme")
TEST_SUFFIXES = (".sh", ".py")


def inclusion_problems(root: Path) -> list[str]:
    included: dict[str, set[str]] = {}
    locations: dict[Path, list[str]] = defaultdict(list)
    problems = []
    for document, language in DOCUMENTS.items():
        path = root / document
        if not path.is_file():
            problems.append(f"{document}: Dokument fehlt")
            continue
        directory = SCRIPT_DIRS[language]
        included[document] = set()
        for script in map(Path, BLOCK.findall(path.read_text())):
            if script.parent != directory:
                problems.append(
                    f"{document}: {script} gehört unter {directory}/"
                )
                continue
            included[document].add(script.name)
            locations[script].append(document)
    for script, documents in locations.items():
        if len(documents) > 1:
            names = ", ".join(dict.fromkeys(documents))
            problems.append(f"{names}: {script}: mehrfach eingebunden")
    for pair in DOCUMENT_PAIRS:
        problems += pair_problems(pair, included)
    return problems


def pair_problems(
    pair: dict[str, str], included: dict[str, set[str]],
) -> list[str]:
    de, en = pair["de"], pair["en"]
    if de not in included or en not in included:
        return []
    names = included[de] | included[en]
    return [
        f"{document}: kein Block für {SCRIPT_DIRS[language] / name}"
        for language, document in pair.items()
        for name in sorted(names - included[document])
    ]


def test_path(root: Path, script: str) -> Path | None:
    """Test des Skripts über den Dateinamen, wie tests/readme/lib.sh."""
    stem = Path(script).stem.replace("-", "_")
    for suffix in TEST_SUFFIXES:
        test = TESTS_DIR / f"test_{stem}{suffix}"
        if (root / test).is_file():
            return test
    return None


def test_link(language: str, document: str, test: Path | None) -> str:
    if test is None:
        return ""
    label = {"de": "Test", "en": "test"}[language]
    target = Path(relpath(test, start=Path(document).parent)).as_posix()
    return f' · <a href="{html.escape(target)}">{label}</a>'
