"""Halt-Auszug im Überblick: aus dem echten Lauf, nicht erfunden.

Der Überblick zeigt gekürzt, wie der letzte Lauf mit echten
Agenten anhielt. Jede Zeile des Auszugs (ohne das Kürzungszeichen
``…``) muss Anfang einer Zeile der vollständigen ``history``-Ausgabe
in Schritt 5 sein; die setzt ``make readme-live``. Der Renderer erzeugt
den Kurzauszug automatisch aus denselben gespeicherten Laufdaten.
"""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.readme_renderer_repo import initialize_renderer_repo

ROOT = Path(__file__).resolve().parents[1]
LEADS = {
    "docs/beispiele/halt-bei-widerspruch.de.md": (
        "So hielt der letzte Lauf mit echten Agenten an"
    ),
    "docs/beispiele/halt-bei-widerspruch.en.md": (
        "This is how the last run with real agents halted"
    ),
}
FULL = "$ ki-dev -f implement history version-fix\n"


def text_block_after(text: str, marker: str) -> list[str]:
    start = text.index(marker)
    match = re.search(r"```text\n(.*?)```", text[start:], re.S)
    assert match, f"kein text-Block nach {marker!r}"
    return match.group(1).splitlines()


def full_history(text: str) -> list[str]:
    start = text.index(FULL) + len(FULL)
    return text[start:text.index("```", start)].splitlines()


@pytest.mark.parametrize("document", sorted(LEADS))
def test_halt_excerpt_matches_live_history(document):
    text = (ROOT / document).read_text(encoding="utf-8")
    excerpt = text_block_after(text, LEADS[document])
    full = full_history(text)
    assert len(excerpt) >= 3, f"{document}: Auszug zu kurz"
    for line in excerpt:
        prefix = line.removesuffix("…").rstrip()
        found = any(candidate.startswith(prefix) for candidate in full)
        assert found, (
            f"{document}: {line!r} steht nicht in der history-Ausgabe "
            "von Schritt 5"
        )


@pytest.fixture
def repo(tmp_path):
    for name in (
        "README.md", "README.en.md", "docs/vertiefung.de.md",
        "docs/vertiefung.en.md",
        "docs/beispiele/halt-bei-widerspruch.de.md",
        "docs/beispiele/halt-bei-widerspruch.en.md",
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
    ):
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, target)
    for name in (
        "readme-scripts", "tests/readme", "docs/beispiele/echtlauf"
    ):
        shutil.copytree(ROOT / name, tmp_path / name)
    initialize_renderer_repo(tmp_path)
    return tmp_path


def render(repo, *args):
    return subprocess.run(
        [sys.executable, str(repo / "scripts/render-readme.py"), *args],
        capture_output=True, text=True, timeout=20,
    )


@pytest.mark.parametrize(
    "state",
    ["waiting_decision", "paused_interactive", "awaiting_input"],
)
def test_saved_history_drives_both_excerpts_and_render_is_idempotent(
    repo, state,
):
    path = repo / "docs/beispiele/echtlauf/9-entscheiden.json"
    entries = json.loads(path.read_text())
    entries[0]["auszug"] = [
        FULL.rstrip(),
        f"Lauf version-fix: {state} nach 3 Runden",
        "  Runde 3  Umsetzer  geändert: andere.py",
        "  Runde 3  Review    decision: Ein neuer Grund",
        "                     mit einer Fortsetzung",
        f"  Halt               {state}",
    ]
    path.write_text(json.dumps(entries))
    original = {name: (repo / name).read_bytes() for name in LEADS}
    assert render(repo, "--check").returncode == 1
    assert original == {
        name: (repo / name).read_bytes() for name in LEADS
    }
    result = render(repo)
    assert result.returncode == 0, result.stderr
    expected = [*entries[0]["auszug"][1:4], entries[0]["auszug"][-1]]
    expected[2] += "…"
    first = {}
    for name, lead in LEADS.items():
        text = (repo / name).read_text()
        assert text_block_after(text, lead) == expected
        full = full_history(text)
        assert full == entries[0]["auszug"][1:]
        first[name] = text
    assert render(repo).returncode == 0
    assert first == {name: (repo / name).read_text() for name in LEADS}
    assert render(repo, "--check").returncode == 0


@pytest.mark.parametrize("invalid", [
    "missing-directory", "missing-file", "json", "encoding", "failed",
    "no-output", "wrong-command", "no-heading", "no-halt", "no-events",
    "invalid-row",
])
@pytest.mark.parametrize("check", [False, True])
def test_missing_or_invalid_history_fails_without_stale_output(
    repo, invalid, check,
):
    directory = repo / "docs/beispiele/echtlauf"
    path = directory / "9-entscheiden.json"
    entries = json.loads(path.read_text())
    if invalid == "missing-directory":
        shutil.rmtree(directory)
    elif invalid == "missing-file":
        path.unlink()
    elif invalid == "json":
        path.write_text("{")
    elif invalid == "encoding":
        path.write_bytes(b"\xff")
    else:
        entry = entries[0]
        if invalid == "failed":
            entry["ergebnis"] = "failed"
            del entry["auszug"]
        elif invalid == "no-output":
            del entry["auszug"]
        elif invalid == "wrong-command":
            entry["auszug"][0] = "$ anderer Befehl"
        elif invalid == "no-heading":
            del entry["auszug"][1]
        elif invalid == "no-halt":
            entry["auszug"].pop()
        elif invalid == "no-events":
            entry["auszug"] = [
                *entry["auszug"][:2], entry["auszug"][-1]
            ]
        else:
            entry["auszug"][2] = "unerwartete Ausgabe"
        path.write_text(json.dumps(entries))
    original = {name: (repo / name).read_bytes() for name in LEADS}
    result = render(repo, *(["--check"] if check else []))
    assert result.returncode == 1
    assert "9-entscheiden.json" in result.stderr
    assert "Traceback" not in result.stderr
    assert original == {
        name: (repo / name).read_bytes() for name in LEADS
    }


@pytest.mark.parametrize("document", sorted(LEADS))
@pytest.mark.parametrize("invalid", ["missing", "duplicate"])
def test_overview_requires_exactly_one_complete_halt_excerpt(
    repo, document, invalid,
):
    path = repo / document
    text = path.read_text()
    if invalid == "missing":
        text = text.replace("<!-- /readme-halt -->", "")
    else:
        text += "\n<!-- readme-halt -->\n<!-- /readme-halt -->\n"
    path.write_text(text)
    result = render(repo, "--check")
    assert result.returncode == 1
    assert f"{document}: Halt-Auszug unvollständig" in result.stderr
    assert path.read_text() == text
