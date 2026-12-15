"""Abflachung: Textabgleich gegen Zeilen von Dateien in
Git-Arbeitsbäumen über git blame (ki-dev-ablauf-urq.19.3).

Alle Tests laden ``split_segments`` über ``import_ops`` aus dem Paket
und lesen Dateien eines echten Git-Repos im ``tmp_path``; Autor- und
Commitzeit jedes Commits sind gleich.
"""

from __future__ import annotations

import json
import os
import subprocess
from datetime import timedelta

import pytest
from plumbum import local

from ki_dev.handoff.package_functions import Context
from tests.abflachung_fixtures import (
    AGENT,
    MARK,
    NAME,
    OWN,
    PARAMS,
    START,
    classes,
    of,
    ops,
    run_ops,
    write_snapshot,
)

HEADING = f"# Notiz zum {MARK}\n"
PASTED = [("user", f"{AGENT}\n\n{OWN}")]


def commit(repo, text, when, name="notiz.md"):
    """``text`` an die Datei anhängen, mit Zeit ``when`` committen."""
    repo.mkdir(parents=True, exist_ok=True)
    stamp = when.isoformat()
    env = os.environ | {
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.invalid",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.invalid",
        "GIT_AUTHOR_DATE": stamp,
        "GIT_COMMITTER_DATE": stamp,
    }
    if not (repo / ".git").exists():
        _git(repo, env, "init", "-q")
    with (repo / name).open("a", encoding="utf-8") as file:
        file.write(text)
    _git(repo, env, "add", name)
    _git(repo, env, "commit", "-q", "-m", "Notiz")


def _git(repo, env, *arguments):
    subprocess.run(
        ["git", *arguments], cwd=repo, env=env, check=True, timeout=30
    )


def files(result):
    """Gelesene Dateien laut Bericht."""
    return result["bericht"]["quellen"]["dateien"]


def test_paragraph_of_older_commit_is_foreign_with_file_ref(tmp_path):
    repo = tmp_path / "doku"
    commit(repo, HEADING, START - timedelta(days=2))
    commit(repo, f"\n{AGENT}\n", START - timedelta(days=1))

    result = run_ops(tmp_path, PASTED, dateien=["doku/*.md"])

    assert classes(result, 1) == [
        ("fremdprosa", "doku/notiz.md#L2-L3"),
        ("eigen", None),
    ]
    assert of(result, 1)[0][0] in AGENT
    assert of(result, 1)[0][2] == 2


@pytest.mark.parametrize("delay", [timedelta(0), timedelta(hours=1)])
def test_line_committed_at_or_after_message_is_no_source(
    tmp_path, delay
):
    commit(tmp_path / "doku", f"{AGENT}\n", START + delay)

    result = run_ops(tmp_path, PASTED, dateien=["doku/*.md"])

    assert classes(result, 1) == [("eigen", None)]
    assert files(result) == 1


def test_file_outside_workdir_is_referenced_with_parent(tmp_path):
    commit(tmp_path / "repo", f"{AGENT}\n", START - timedelta(days=1))
    workdir = tmp_path / "arbeit"
    workdir.mkdir()

    result = run_ops(workdir, PASTED, dateien=["../repo/*.md"])

    assert classes(result, 1)[0] == (
        "fremdprosa",
        "../repo/notiz.md#L1-L1",
    )


def test_report_counts_read_files(tmp_path):
    repo = tmp_path / "doku"
    commit(repo, f"{AGENT}\n", START - timedelta(days=1))
    commit(repo, HEADING, START - timedelta(days=1), name="andere.md")

    result = run_ops(tmp_path, PASTED, dateien=["doku/*.md", "doku/*"])

    assert files(result) == 2
    assert result["bericht"]["quellen"]["gehalten"] == 1
    assert MARK not in json.dumps(result["bericht"], ensure_ascii=False)


def test_empty_file_list_reads_no_file_and_keeps_segments(tmp_path):
    commit(tmp_path / "doku", f"{AGENT}\n", START - timedelta(days=1))

    result = run_ops(tmp_path, PASTED)

    assert files(result) == 0
    assert classes(result, 1) == [("eigen", None)]


def split(tmp_path, *patterns, **params):
    write_snapshot(tmp_path, PASTED)
    event = ops().build_inventory(
        Context(tmp_path, {}, {"snapshot": NAME})
    )
    assert event == "inventoried"
    return ops().split_segments(
        Context(
            tmp_path,
            {},
            PARAMS | {"dateien": list(patterns)} | params,
        )
    )


def loose_file(tmp_path):
    """Datei außerhalb eines Git-Repos unter ``lose/``."""
    plain = tmp_path / "lose"
    plain.mkdir()
    (plain / "notiz.md").write_text(f"{AGENT}\n", "utf-8")


def test_blame_failure_names_file_without_process_output(tmp_path):
    loose_file(tmp_path)

    event = split(tmp_path, "lose/*.md")

    assert event["event"] == "invalid"
    meldung = event["meldung"]
    assert meldung.startswith("lose/notiz.md: git blame endet mit Exit")
    assert "fatal" not in meldung and "repository" not in meldung
    assert not (tmp_path / "daten" / "abschnitte.jsonl").exists()


def test_glob_without_match_names_its_field_path(tmp_path):
    commit(tmp_path / "doku", f"{AGENT}\n", START - timedelta(days=1))

    event = split(tmp_path, "doku/*.md", "fehlt/*.md")

    assert event == {
        "event": "invalid",
        "meldung": "params.segments.dateien.1: keine Datei",
    }


def test_missing_git_is_start_failure_naming_file(tmp_path):
    loose_file(tmp_path)
    empty = tmp_path / "leer"
    empty.mkdir()

    with local.env(PATH=str(empty)):
        event = split(tmp_path, "lose/*.md")

    assert event == {
        "event": "invalid",
        "meldung": "lose/notiz.md: git nicht startbar",
    }


def test_slow_git_is_timeout_naming_file(tmp_path):
    loose_file(tmp_path)
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "git").write_text("#!/bin/sh\nexec sleep 30\n", "utf-8")
    (fake / "git").chmod(0o755)

    with local.env(PATH=f"{fake}{os.pathsep}{local.env['PATH']}"):
        event = split(tmp_path, "lose/*.md", blame_timeout_s=1)

    assert event == {
        "event": "invalid",
        "meldung": "lose/notiz.md: git blame nach 1 s abgebrochen",
    }
