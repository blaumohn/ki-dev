"""Selbstanwendung aus Git zählen; --check prüft den Schnappschuss."""

import re
import shlex
import shutil
import sys
from pathlib import Path

import pytest
from plumbum import local

from tests.readme_renderer_repo import copy_renderer_repo

ROOT = Path(__file__).resolve().parents[1]
READMES = ("README.md", "README.en.md")
BLOCK = re.compile(
    r"<!-- readme-selbst -->\n(.*?)<!-- /readme-selbst -->", re.S,
)


@pytest.fixture
def repo(tmp_path):
    return copy_renderer_repo(ROOT, tmp_path)


def commit(repo, day, message):
    with local.env(
        GIT_AUTHOR_DATE=f"{day}T12:00:00Z",
        GIT_COMMITTER_DATE=f"{day}T12:00:00Z",
    ):
        local["git"].run(
            args=["-C", repo, "-c", "user.name=Test",
                  "-c", "user.email=test@example.org",
                  "-c", "commit.gpgsign=false", "commit",
                  "--allow-empty", "-qm", message],
            retcode=0, timeout=10,
        )


def render(repo, *args):
    return local[sys.executable].run(
        args=[repo / "scripts/render-readme.py", *args],
        retcode=None, timeout=20,
    )


def body(repo, name):
    return BLOCK.search((repo / name).read_text())[1]


def test_counts_marked_commits_per_day_from_head(repo):
    # Aufsteigende Historie: der vor dem Start liegende Tag zählt nicht.
    commit(repo, "2026-11-11", "Alt\n\nGenerated-by: ki-dev")
    commit(repo, "2026-11-12", "Erster\n\nGenerated-by: ki-dev")
    commit(
        repo, "2026-11-12", "Zweiter\n\nGenerated-by: ki-dev (Versuch)",
    )
    commit(repo, "2026-11-13", "Ohne Vermerk")
    commit(repo, "2026-11-13", "Falsch\n\nGenerated-by: ki-device")
    commit(repo, "2026-11-13", "Fließtext Generated-by: ki-dev")
    commit(repo, "2026-11-14", "Dritter\n\nGenerated-by: ki-dev")
    code, _, err = render(repo)
    assert code == 0, err
    for name in READMES:
        text = body(repo, name)
        rows = re.findall(r"^\| (2026-\S+) \| (\d+) \|$", text, re.M)
        assert rows == [("2026-11-12", "2"), ("2026-11-14", "1")]
        command = re.search(r"```bash\n(.*?)\n```", text, re.S)[1]
        # Der dokumentierte Befehl liefert genau die gezählten Tage.
        argv = shlex.split(command)
        with local.cwd(repo):
            output = local[argv[0]].run(
                args=argv[1:], retcode=0, timeout=10,
            )[1]
        assert sorted(output.splitlines()) == [
            "2026-11-12", "2026-11-12", "2026-11-14",
        ]


def test_no_marked_commits_renders_none(repo):
    commit(repo, "2026-11-12", "Ein manueller Commit")
    code, _, err = render(repo)
    assert code == 0, err
    assert "| keine | 0 |" in body(repo, "README.md")
    assert "| none | 0 |" in body(repo, "README.en.md")


def test_check_stays_green_after_another_marked_commit(repo):
    commit(repo, "2026-11-12", "Erster\n\nGenerated-by: ki-dev")
    assert render(repo)[0] == 0
    before = {name: (repo / name).read_bytes() for name in READMES}
    commit(repo, "2026-11-12", "Zweiter\n\nGenerated-by: ki-dev")
    code, _, err = render(repo, "--check")
    assert code == 0, err
    assert before == {
        name: (repo / name).read_bytes() for name in READMES
    }
    assert render(repo)[0] == 0
    for name in READMES:
        assert "| 2026-11-12 | 2 |" in body(repo, name)


@pytest.mark.parametrize("name", READMES)
@pytest.mark.parametrize("part", (
    "<!-- readme-selbst -->", "<!-- /readme-selbst -->",
    "|---|---|", "\ngit log HEAD",
))
def test_check_rejects_missing_parts_without_writing(repo, name, part):
    path = repo / name
    path.write_text(path.read_text().replace(part, "", 1))
    before = path.read_bytes()
    code, _, err = render(repo, "--check")
    assert code == 1
    assert f"{name}: Selbst-Tabelle" in err
    assert path.read_bytes() == before


def test_missing_git_history_is_not_an_empty_count(repo):
    shutil.rmtree(repo / ".git")
    before = (repo / "README.md").read_bytes()
    code, _, err = render(repo)
    assert code == 1
    assert "Git-Historie" in err
    assert "Traceback" not in err
    assert (repo / "README.md").read_bytes() == before


@pytest.mark.parametrize("name,header", (
    ("README.md", "| Tag | Commits mit Generated-by: ki-dev |"),
    ("README.en.md", "| Day | Commits with Generated-by: ki-dev |"),
))
def test_check_requires_table_header(repo, name, header):
    path = repo / name
    path.write_text(path.read_text().replace(header, "| Alt | Zahl |"))
    code, _, err = render(repo, "--check")
    assert code == 1
    assert "Tabellenkopf" in err


def test_readme_head_status_and_links_follow_the_contract():
    german = (ROOT / "README.md").read_text()
    head = german.split("## Inhalt")[0]
    for sentence in (
        "Ich habe ki-dev gebaut, um mit ein paar Basis-Konten wirksam "
        "mit KI-Agenten entwickeln zu können.",
        "Mit Projektverwaltungs-Graph, Rollen und Abläufen kann man "
        "mit einer Zustandsmaschine den Kontext für ein Modell geben.",
    ):
        assert f"„{sentence}“" in head
    status = german.split("## Stand\n")[1].split("\n## ")[0]
    assert (
        "Eine Planungssitzung hat nach der Kompaktion kein "
        "vollständiges Transkript: 80 % der Planung sind Müll."
    ) in status
    for name, section, following, language in (
        ("README.md", "ki-dev an sich selbst", "Ausprobieren", "de"),
        ("README.en.md", "ki-dev on itself", "Try it", "en"),
    ):
        text = (ROOT / name).read_text()
        assert text.index(f"## {section}") < text.index(
            f"## {following}"
        )
        assert "rounding:" in text.split("</pre>")[0]
        for target in (
            "flow_ops/implement/ops.py", "wirksamkeitsmessung",
            "zielbild",
        ):
            assert target not in text
        checked = [
            line for line in text.splitlines() if line.startswith(
                ("| **Mit echten", "| **Mit vorgegebenen",
                 "| **With real", "| **With scripted")
            )
        ]
        assert len(checked) == 2
        assert all(
            f"docs/beispiele/halt-bei-widerspruch.{language}.md" in line
            for line in checked
        )
