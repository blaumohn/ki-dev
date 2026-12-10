"""Sammelexport: Sitzungen ohne Dialog zählen statt als Fehler."""

import pytest
from typer.testing import CliRunner

from ki_dev.cli import app
from ki_dev.xdg_paths import transcripts_dir
from tests import claude_session_fixtures as claude
from tests.codex_session_fixtures import (
    SECRET,
    assistant,
    dialog,
    session_meta,
    write_session,
)

runner = CliRunner()
SID = "0199aaaa-bbbb-cccc-dddd-eeeeffff0001"
OTHER = "0199bbbb-bbbb-cccc-dddd-eeeeffff0002"
STAMP = "2026-10-28T12:00:00Z"


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    codex = tmp_path / "codex"
    projects = tmp_path / "claude"
    codex.mkdir()
    projects.mkdir()
    monkeypatch.setenv("KI_DEV_CODEX_SESSIONS_DIR", str(codex))
    monkeypatch.setenv("KI_DEV_CLAUDE_SESSIONS_DIR", str(projects))
    monkeypatch.delenv("CODEX_HOME", raising=False)
    return tmp_path, codex, projects


def add_codex(root):
    rows = dialog(1)
    rows[-1]["timestamp"] = "2026-10-28T15:00:00Z"
    write_session(root, SID, [session_meta(SID), *rows])


def snapshots(work):
    return sorted(transcripts_dir().glob("*.jsonl"))


def archive(*args):
    return runner.invoke(app, ["session", "transcript", *args])


def add_empty_sessions(codex, projects):
    """Leere Codex-Sitzung (nur T0) und Claude-Sitzung ohne Beitrag."""
    write_session(codex, OTHER, [session_meta(OTHER, STAMP)])
    rows = claude.chain([claude.local_command(), claude.tool_result()])
    for row in rows:
        row["timestamp"] = STAMP
    claude.write_session(projects, claude.SESSION, rows)


@pytest.mark.parametrize("args", [["--all"], ["--since", "2026-10-28"]])
def test_batch_skips_and_counts_sessions_without_dialog(env, args):
    work, codex, projects = env
    add_codex(codex)
    add_empty_sessions(codex, projects)
    result = archive(*args)
    assert result.exit_code == 0, result.stderr
    [saved] = snapshots(work)
    assert result.stdout.strip() == saved.as_posix()
    assert SID[:8] in saved.name
    assert "1 archiviert" in result.stderr
    assert "2 ohne Dialog" in result.stderr
    assert "0 Fehler" in result.stderr


def test_sessions_without_dialog_write_no_error_line(env):
    work, codex, projects = env
    add_codex(codex)
    add_empty_sessions(codex, projects)
    result = archive("--all")
    assert OTHER not in result.stderr
    assert claude.SESSION not in result.stderr
    assert [line for line in result.stderr.splitlines() if line] == [
        "1 archiviert oder bereits vorhanden; 2 ohne Dialog; "
        "0 außerhalb des Zeitraums; 0 Fehler."
    ]
    assert len(snapshots(work)) == 1


@pytest.mark.parametrize(
    ("agent", "session_id", "problem"),
    [
        ("codex", OTHER, "keine Dialognachrichten"),
        ("claude", claude.SESSION, "keine Transkriptbeitraege"),
    ],
)
def test_single_call_for_empty_session_stays_exit_1(
    env,
    agent,
    session_id,
    problem,
):
    work, codex, projects = env
    add_empty_sessions(codex, projects)
    result = archive(session_id, "--agent", agent)
    assert result.exit_code == 1
    assert problem in result.stderr
    assert snapshots(work) == []


@pytest.mark.parametrize("args", [["--all"], ["--since", "2026-10-28"]])
def test_t0_with_other_finding_stays_batch_error(env, args):
    work, codex, _ = env
    add_codex(codex)
    write_session(
        codex,
        OTHER,
        [session_meta(OTHER, STAMP), assistant(1, phase="unbekannt")],
    )
    result = archive(*args)
    assert result.exit_code == 1
    assert OTHER in result.stderr
    assert "T0" in result.stderr and "T5" in result.stderr
    assert "0 ohne Dialog" in result.stderr
    assert "1 Fehler" in result.stderr
    assert len(snapshots(work)) == 1


@pytest.mark.parametrize(
    "rows",
    [
        [{"secret": SECRET}],
        [session_meta(SID, STAMP), {"secret": SECRET}],
    ],
)
def test_t0_without_own_session_meta_stays_batch_error(env, rows):
    work, codex, _ = env
    write_session(codex, OTHER, rows)
    result = archive("--all")
    assert result.exit_code == 1
    assert f"codex {OTHER}: T0" in result.stderr
    assert SECRET not in result.stdout + result.stderr
    assert "0 ohne Dialog" in result.stderr
    assert "1 Fehler" in result.stderr
    assert snapshots(work) == []
