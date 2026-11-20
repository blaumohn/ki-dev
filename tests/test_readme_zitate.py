"""Repo-Zitate: wörtlich, historisch bestätigt, bewusst erneuerbar."""

from __future__ import annotations

import importlib.util
import shutil
import sys
import tomllib
from pathlib import Path

import pytest
from plumbum import local

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "readme_zitate", ROOT / "scripts/readme_zitate.py"
)
zitate = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = zitate
SPEC.loader.exec_module(zitate)
DOCUMENT = "README.md"
SOURCE = "example.toml"
ORIGINAL = '# Erklärung\nevent = "PASS"\n'
BLOCK = (
    f"<!-- zitat: {SOURCE}, Zeilen 1-2 -->\n"
    f"```toml\n{ORIGINAL}```\n<!-- /zitat -->"
)


def git(repo, *args):
    return local["git"].run(
        args=["-C", repo, *args], retcode=0, timeout=10,
    )[1]


def commit(repo):
    git(repo, "add", ".")
    git(
        repo, "-c", "user.name=Test",
        "-c", "user.email=test@example.org",
        "-c", "commit.gpgsign=false", "commit", "-qm", "Teststand",
    )


@pytest.fixture
def repo(tmp_path):
    git(tmp_path, "init", "-q")
    (tmp_path / SOURCE).write_text(ORIGINAL)
    (tmp_path / DOCUMENT).write_text(BLOCK)
    commit(tmp_path)
    return tmp_path


def sync(repo, refresh=False):
    return zitate.sync_quotes(
        repo, DOCUMENT, (repo / DOCUMENT).read_text(), refresh
    )


def test_committed_literal_quote_passes(repo):
    assert sync(repo) == (BLOCK, [])


@pytest.mark.parametrize("before,after", [
    ('"PASS"', '"fix"'), ("Erklärung", "Neue Erklärung"),
])
def test_source_change_requires_explicit_refresh(repo, before, after):
    changed = ORIGINAL.replace(before, after)
    (repo / SOURCE).write_text(changed)
    # Auch ein anderer README-Commit bestätigt den Block nicht erneut.
    (repo / DOCUMENT).write_text("Einleitung\n\n" + BLOCK)
    commit(repo)
    _, problems = sync(repo)
    assert len(problems) == 1
    assert "seit Bestätigung geändert" in problems[0]
    assert "--refresh-quotes" in problems[0]
    # Normaler Renderlauf bestätigt nicht stillschweigend.
    assert (repo / DOCUMENT).read_text().endswith(BLOCK)
    rendered, problems = sync(repo, refresh=True)
    assert problems == []
    assert changed in rendered
    (repo / DOCUMENT).write_text(rendered)
    assert sync(repo)[1] == []
    commit(repo)
    assert sync(repo)[1] == []


def test_change_outside_quoted_lines_does_not_require_refresh(repo):
    (repo / SOURCE).write_text(ORIGINAL + "# außerhalb\n")
    commit(repo)
    assert sync(repo) == (BLOCK, [])


def test_new_quote_uses_current_source(tmp_path):
    git(tmp_path, "init", "-q")
    (tmp_path / SOURCE).write_text(ORIGINAL)
    (tmp_path / DOCUMENT).write_text(BLOCK)
    assert sync(tmp_path) == (BLOCK, [])
    git(tmp_path, "add", ".")
    assert sync(tmp_path) == (BLOCK, [])


def test_modified_quote_must_still_be_literal(repo):
    (repo / DOCUMENT).write_text(BLOCK.replace("Erklärung", "Falsch"))
    assert "Zitat weicht von der Quelle ab" in sync(repo)[1][0]
    assert sync(repo, refresh=True) == (BLOCK, [])


def test_new_confirmation_survives_later_unrelated_commit(repo):
    (repo / SOURCE).write_text(ORIGINAL.replace("PASS", "fix"))
    rendered, problems = sync(repo, refresh=True)
    assert problems == []
    (repo / DOCUMENT).write_text(rendered)
    commit(repo)
    (repo / DOCUMENT).write_text("Einleitung\n\n" + rendered)
    commit(repo)
    assert sync(repo)[1] == []
    (repo / SOURCE).write_text(ORIGINAL)
    assert "seit Bestätigung geändert" in sync(repo)[1][0]


def test_shallow_clone_requires_complete_history(repo, tmp_path):
    clone = tmp_path / "clone"
    git(tmp_path, "clone", "-q", "--depth=1", repo.as_uri(), str(clone))
    for refresh in (False, True):
        _, problems = sync(clone, refresh=refresh)
        assert len(problems) == 1
        assert "Git-Historie fehlt (flacher Klon)" in problems[0]


def test_missing_git_history_is_an_error(tmp_path):
    (tmp_path / SOURCE).write_text(ORIGINAL)
    (tmp_path / DOCUMENT).write_text(BLOCK)
    assert "Git-Historie" in sync(tmp_path)[1][0]


@pytest.mark.parametrize("block", [
    BLOCK.replace("<!-- /zitat -->", ""),
    BLOCK.replace("Zeilen 1-2", "Zeilen 2-1"),
    BLOCK.replace("Zeilen 1-2", "Zeilen 1-20"),
    BLOCK.replace(SOURCE, "../outside.toml"),
])
def test_invalid_quote_fails_explicitly(repo, block):
    (repo / DOCUMENT).write_text(block)
    assert sync(repo)[1]


def test_missing_source_at_reference_is_an_error(repo):
    (repo / SOURCE).unlink()
    commit(repo)
    (repo / SOURCE).write_text(ORIGINAL)
    # Neu bestätigter Block, aber seine Quelle fehlt in diesem Commit.
    (repo / DOCUMENT).write_text(BLOCK.replace("```toml", "```"))
    git(repo, "add", DOCUMENT)
    git(
        repo, "-c", "user.name=Test",
        "-c", "user.email=test@example.org",
        "-c", "commit.gpgsign=false", "commit", "-qm", "Bestätigung",
    )
    assert "am Bezugspunkt fehlt" in sync(repo)[1][0]


@pytest.fixture
def cli_repo(repo):
    for name in (
        "scripts/render-readme.py", "scripts/readme_results.py",
        "scripts/readme_zitate.py", "scripts/readme_selbst.py",
        "README.md", "README.en.md",
        "docs/vertiefung.de.md", "docs/vertiefung.en.md",
        "docs/beispiele/halt-bei-widerspruch.de.md",
        "docs/beispiele/halt-bei-widerspruch.en.md",
        "src/ki_dev/flow/patterns/review.toml",
        "docs/beispiele/rounding/laeufe/rounding-1/history.txt",
        "docs/beispiele/rounding/laeufe/rounding-2/history.txt",
        "docs/beispiele/rounding/laeufe/rounding-1/handoff-worker.md",
        "docs/beispiele/rounding/laeufe/rounding-3/history.txt",
        "docs/beispiele/echtlauf/9-entscheiden.json",
    ):
        target = repo / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, target)
    shutil.copytree(ROOT / "readme-scripts", repo / "readme-scripts")
    shutil.copytree(ROOT / "tests/readme", repo / "tests/readme")
    # Das Beispielzitat ergänzt die echten Renderer-Eingaben.
    with (repo / DOCUMENT).open("a") as document:
        document.write("\n\n" + BLOCK + "\n")
    commit(repo)
    return repo


def render(repo, *args):
    return local[sys.executable].run(
        args=[repo / "scripts/render-readme.py", *args],
        retcode=None, timeout=20,
    )


def test_cli_check_and_explicit_refresh(cli_repo):
    # Navigation des um das Beispiel ergänzten Dokuments normalisieren.
    assert render(cli_repo)[0] == 0
    commit(cli_repo)
    assert render(cli_repo, "--check")[0] == 0
    (cli_repo / SOURCE).write_text(ORIGINAL.replace("Erklärung", "Neu"))
    unchanged = (cli_repo / DOCUMENT).read_text()
    for args in [("--check",), ()]:
        code, _, err = render(cli_repo, *args)
        assert code == 1
        assert "seit Bestätigung geändert" in err
        assert (cli_repo / DOCUMENT).read_text() == unchanged
    assert render(cli_repo, "--refresh-quotes")[0] == 0
    assert "# Neu" in (cli_repo / DOCUMENT).read_text()
    assert render(cli_repo, "--check")[0] == 0
    commit(cli_repo)
    assert render(cli_repo, "--check")[0] == 0


def test_cli_check_in_shallow_clone_fails(cli_repo, tmp_path):
    clone = tmp_path / "shallow"
    git(
        tmp_path, "clone", "-q", "--depth=1",
        cli_repo.as_uri(), str(clone),
    )
    code, _, err = render(clone, "--check")
    assert code == 1
    assert "Git-Historie fehlt (flacher Klon)" in err


ROUNDING_SOURCES = (
    "docs/beispiele/rounding/laeufe/rounding-1/history.txt",
    "docs/beispiele/rounding/laeufe/rounding-2/history.txt",
    "docs/beispiele/rounding/laeufe/rounding-1/handoff-worker.md",
    "docs/beispiele/rounding/laeufe/rounding-3/history.txt",
)


def test_readmes_quote_the_same_four_views_of_rounding():
    variants = [
        zitate.parse_quotes((ROOT / name).read_text())
        for name in ("README.md", "README.en.md")
    ]
    for quotes in variants:
        assert tuple(q.source for q in quotes) == ROUNDING_SOURCES
        for quote in quotes:
            source = (ROOT / quote.source).read_text()
            assert quote.body == zitate.lines(source, quote)
    signatures = [
        [(q.source, q.first, q.last, q.body) for q in quotes]
        for quotes in variants
    ]
    assert signatures[0] == signatures[1]
    english = (ROOT / "README.en.md").read_text()
    assert "translated from German" in english


@pytest.mark.parametrize("sentence", (
    (
        'Zum Kellner: Ich habe einen Fisch bestellt, und Sie '
        'bringen mir ein Kilo Erdnüsse!'
    ),
    (
        'Wie vermeidet man Zombie-Umsetzungen? Wie kann der '
        'Umsetzer besser gesteuert werden?'
    ),
    (
        'Agenten hören in solchen Fällen nicht von selbst auf, '
        'sondern versuchen nur weitere Wege: hoher '
        'Token-Verbrauch.'
    ),
    (
        'Nicht lösbar heißt: Er kann es nicht lösen und soll das '
        'melden. Versucht er, die Datei zu ändern, ist das ein '
        'Misserfolg.'
    ),
    (
        'Globale Prompts wie AGENTS.md heißen großer Overhead und '
        'Inkohärenz.'
    ),
    (
        'Ein Vorgang soll nur enthalten, was man für die '
        'Umsetzung braucht.'
    ),
    (
        '80 % der Tokens für fünf Stunden in einer halben Stunde: '
        'Das ist ein Token-Werfer. Kein Verhältnis zwischen '
        'Ergebnis und Verbrauch.'
    ),
))
def test_author_quotes_are_literal(sentence):
    assert f"„{sentence}“" in (ROOT / "README.md").read_text()


@pytest.mark.parametrize("source", (*ROUNDING_SOURCES,
    "src/ki_dev/flow/patterns/review.toml",
))
def test_cli_check_reports_missing_quote_source_without_writing(
    cli_repo, source,
):
    (cli_repo / source).unlink()
    documents = ("README.md", "README.en.md",
                 "docs/beispiele/halt-bei-widerspruch.de.md",
                 "docs/beispiele/halt-bei-widerspruch.en.md")
    before = {
        name: (cli_repo / name).read_bytes() for name in documents
    }
    code, _, err = render(cli_repo, "--check")
    assert code == 1
    assert source in err
    assert "Traceback" not in err
    assert before == {
        name: (cli_repo / name).read_bytes() for name in documents
    }


def test_documented_handoff_length_and_limit_match_the_sources():
    handoff = (ROOT / ROUNDING_SOURCES[2]).read_text()
    config = tomllib.loads((ROOT / "pyproject.toml").read_text())
    limit = config["tool"]["ki-dev"]["handoff"]["base_max_chars"]
    assert len(handoff) <= limit
    for name in ("README.md", "README.en.md"):
        text = (ROOT / name).read_text()
        assert str(len(handoff)) in text
        assert str(limit) in text
