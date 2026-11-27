"""Der Renderer verarbeitet zwei DE/EN-Dokumentpaare."""

import json
import sys
from pathlib import Path

import pytest
from plumbum import local

from tests.readme_renderer_repo import copy_renderer_repo, script_block

ROOT = Path(__file__).resolve().parents[1]
ROOT_DOCS = ("README.md", "README.en.md")
PAGES = ("docs/beispiele/README.md", "docs/beispiele/README.en.md")
PREFIXES = ("readme-scripts", "readme-scripts/en")
PAGE_SCRIPT = "3-agenten.sh"


@pytest.fixture
def repo(tmp_path):
    documents = {}
    for readme, page, directory, toc in zip(
        ROOT_DOCS, PAGES, PREFIXES, ("Inhalt", "Contents"), strict=True,
    ):
        documents[readme] = script_block(f"{directory}/1-setup.sh")
        documents[page] = (
            f"## {toc}\n\n"
            "<!-- readme-inhalt -->\n<!-- /readme-inhalt -->\n\n"
            "## rounding\n\n"
            + script_block(f"{directory}/{PAGE_SCRIPT}")
            + "\n## Ende\n"
        )
    return copy_renderer_repo(ROOT, tmp_path, documents)


def render(repo, *args):
    return local[sys.executable].run(
        args=[repo / "scripts/render-readme.py", *args],
        cwd=repo, retcode=None, timeout=20,
    )


def test_both_pairs_render_with_status_links_relative_to_document(repo):
    results = repo / "results"
    results.mkdir()
    for script in ("1-setup.sh", PAGE_SCRIPT):
        (results / f"{Path(script).stem}.json").write_text(json.dumps([{
            "skript": script, "parameter": {}, "ergebnis": "passed",
            "datum": "2026-11-25T05:07:02Z",
            "auszug": [f"Ausgabe {script}"],
        }]))
    code, _, error = render(repo, "--write", results)
    assert code == 0, error

    for readme, page, label, status, toc, back in zip(
        ROOT_DOCS, PAGES, ("Test", "test"),
        ("Im leeren Container ausgeführt", "Run in an empty container"),
        ("inhalt", "contents"), ("↑ Zum Inhalt", "↑ Back to contents"),
        strict=True,
    ):
        root_text = (repo / readme).read_text()
        page_text = (repo / page).read_text()
        assert (
            f'✓ {status} · <a href="tests/readme/test_1_setup.sh">'
            f"{label}</a>"
        ) in root_text
        assert (
            f"✓ {status} · <a "
            f'href="../../tests/readme/test_3_agenten.sh">{label}</a>'
        ) in page_text
        assert "\nAusgabe 1-setup.sh\n" in root_text
        assert f"\nAusgabe {PAGE_SCRIPT}\n" in page_text
        assert "- [rounding](#rounding)" in page_text
        assert f'<a href="#{toc}">{back}</a>' in page_text

    code, _, error = render(repo, "--check")
    assert code == 0, error


def test_pair_requires_the_same_scripts_even_if_present_elsewhere(repo):
    en_page = repo / PAGES[1]
    en_readme = repo / ROOT_DOCS[1]
    script = f"{PREFIXES[1]}/{PAGE_SCRIPT}"
    en_page.write_text("# Examples\n")
    en_readme.write_text(
        en_readme.read_text() + "\n" + script_block(script)
    )

    code, _, error = render(repo, "--check")
    assert code == 1
    assert f"{PAGES[1]}: kein Block für {script}" in error


def test_same_language_rejects_script_in_both_pairs(repo):
    for name, directory in zip(ROOT_DOCS, PREFIXES, strict=True):
        readme = repo / name
        block = script_block(f"{directory}/{PAGE_SCRIPT}")
        readme.write_text(readme.read_text() + "\n" + block)

    code, _, error = render(repo, "--check")
    assert code == 1
    for name, page, directory in zip(
        ROOT_DOCS, PAGES, PREFIXES, strict=True,
    ):
        assert (
            f"{name}, {page}: {directory}/{PAGE_SCRIPT}: "
            "mehrfach eingebunden"
        ) in error


def test_missing_page_is_reported(repo):
    (repo / PAGES[1]).unlink()
    code, _, error = render(repo, "--check")
    assert code == 1
    assert f"{PAGES[1]}: Dokument fehlt" in error


def test_changed_page_block_fails_check(repo):
    page = repo / PAGES[0]
    original = page.read_text()
    changed = original.replace("start \"$BEAD\"", "stop \"$BEAD\"", 1)
    assert changed != original
    page.write_text(changed)

    code, _, error = render(repo, "--check")
    assert code == 1
    assert f"{PAGES[0]}: weicht ab" in error
    assert page.read_text() == changed


@pytest.mark.parametrize("with_output", [False, True])
def test_missing_bash_close_reports_page(repo, with_output):
    page = repo / PAGES[0]
    text = page.read_text()
    changed = text.replace("\n```\n", "\n", 1)
    if with_output:
        changed = changed.replace(
            "\n<!-- /readme-script -->",
            "\n\n```text\nAusgabe\n```\n<!-- /readme-script -->", 1,
        )
    page.write_text(changed)

    code, _, error = render(repo, "--check")
    assert code == 1
    assert f"{PAGES[0]}: {PREFIXES[0]}/{PAGE_SCRIPT}:" in error
    assert "bash-Codeblock ohne schließenden Zaun" in error
    assert "Traceback" not in error
    assert page.read_text() == changed


def test_unclosed_output_reports_page(repo):
    page = repo / PAGES[0]
    changed = page.read_text().replace(
        "\n<!-- /readme-script -->",
        "\n\n```text\nAusgabe\n<!-- /readme-script -->", 1,
    )
    page.write_text(changed)

    code, _, error = render(repo, "--check")
    assert code == 1
    assert f"{PAGES[0]}: {PREFIXES[0]}/{PAGE_SCRIPT}:" in error
    assert "text-Codeblock ohne schließenden Zaun" in error
    assert "Traceback" not in error


@pytest.mark.parametrize("script", [
    "5-starten", "9-entscheiden", "9-ergebnis",
    "9-loesbar", "3-agenten",
])
def test_page_blocks_show_the_recorded_results(script):
    capture = ROOT / "docs/beispiele/echtlauf" / f"{script}.json"
    [result] = json.loads(capture.read_text())
    excerpt = "\n".join(result["auszug"])
    year, month, day = result["datum"][:10].split("-")
    agents = result["agenten"].items()
    origin = " · ".join([
        f"ki-dev {result['stand']}",
        *(f"{role}: {agent}" for role, agent in agents),
    ])
    for page, directory, status in zip(
        PAGES, PREFIXES,
        (f"Ausgabe vom {day}.{month}.{year}",
         f"Output of {year}-{month}-{day}"),
        strict=True,
    ):
        text = (ROOT / page).read_text()
        marker = f"<!-- readme-script: {directory}/{script}.sh -->"
        _, found, content = text.partition(marker)
        assert found, f"{page}: {marker} fehlt"
        block = content.split("<!-- /readme-script -->", 1)[0]
        assert f"<sub>{status} · {origin} · " in block
        assert f"\n```text\n{excerpt}\n```\n" in block
