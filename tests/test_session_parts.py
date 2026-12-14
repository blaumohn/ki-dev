"""CLI-Nachweise: dieselbe Claude-ID in mehreren Projektordnern."""

import json
import os

import pytest
from typer.testing import CliRunner

from ki_dev.cli import app
from ki_dev.session_snapshot import read_snapshot
from ki_dev.xdg_paths import transcripts_dir
from tests import claude_session_fixtures as claude
from tests import codex_session_fixtures as codex

runner = CliRunner()
SID = claude.SESSION
CODEX_ID = "0199aaaa-bbbb-cccc-dddd-eeeeffff0001"
# Der Ordnername allein ergäbe die umgekehrte Reihenfolge.
EARLY, LATE = "-z-lokal", "-a-container"
TEIL1 = "261005T10_claude_1c0aaaaa-teil1.jsonl"
TEIL2 = "261005T10_claude_1c0aaaaa-teil2.jsonl"


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for name, variable in (
        ("codex", "KI_DEV_CODEX_SESSIONS_DIR"),
        ("claude", "KI_DEV_CLAUDE_SESSIONS_DIR"),
    ):
        (tmp_path / name).mkdir()
        monkeypatch.setenv(variable, str(tmp_path / name))
    monkeypatch.delenv("CODEX_HOME", raising=False)
    return tmp_path


def claude_part(work, project, question, second, mtime=None):
    rows = claude.chain(
        [
            claude.human(question),
            claude.reply("Antwort", message_id="msg_1"),
        ],
        start_second=second,
    )
    path = claude.write_session(work / "claude", SID, rows, project)
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return path


def two_parts(work):
    claude_part(work, LATE, "Frage Container", 30, mtime=200)
    claude_part(work, EARLY, "Frage lokal", 0, mtime=100)


def snapshots(work):
    return sorted(transcripts_dir().glob("*.jsonl"))


def header(path):
    return json.loads(path.read_text().splitlines()[0])


def invoke(*args):
    return runner.invoke(app, ["session", *args])


def test_all_archives_each_part_earliest_first(env):
    two_parts(env)
    result = invoke("transcript", "--all")
    assert result.exit_code == 0, result.stderr
    assert [p.name for p in snapshots(env)] == [TEIL1, TEIL2]
    first, second = snapshots(env)
    assert header(first)["project"] == EARLY
    assert header(second)["project"] == LATE
    assert "Frage lokal" in first.read_text()


def test_project_names_folder_for_claude_and_null_for_codex(env):
    claude_part(env, "-workspace", "Frage", 0)
    codex.write_session(
        env / "codex",
        CODEX_ID,
        [codex.session_meta(CODEX_ID), *codex.dialog(1)],
    )
    result = invoke("transcript", "--all")
    assert result.exit_code == 0, result.stderr
    projects = {
        header(path)["agent"]: header(path)["project"]
        for path in snapshots(env)
    }
    assert projects == {"claude": "-workspace", "codex": None}


def test_single_source_keeps_name_without_part(env):
    claude_part(env, "-workspace", "Frage", 0)
    result = invoke("transcript", SID, "--agent", "claude")
    assert result.exit_code == 0, result.stderr
    [path] = snapshots(env)
    assert path.name == "261005T10_claude_1c0aaaaa.jsonl"
    assert result.stdout.strip() == path.as_posix()


def test_second_run_and_snapshot_without_project_are_reused(env):
    two_parts(env)
    first = invoke("transcript", "--all")
    again = invoke("transcript", "--all")
    assert again.exit_code == 0, again.stderr
    assert again.stdout == first.stdout
    assert len(snapshots(env)) == 2
    old, _ = snapshots(env)
    lines = old.read_text().splitlines()
    meta = json.loads(lines[0])
    del meta["project"]
    old.write_text("\n".join([json.dumps(meta), *lines[1:]]) + "\n")
    before = old.read_bytes()
    assert read_snapshot(old).transcript.project is None
    third = invoke("transcript", "--all")
    assert third.exit_code == 0, third.stderr
    assert third.stdout == first.stdout
    assert old.read_bytes() == before
    assert len(snapshots(env)) == 2


def test_byte_equal_sources_in_two_folders_give_one_file(env):
    claude_part(env, LATE, "Frage", 0)
    claude_part(env, EARLY, "Frage", 0)
    result = invoke("transcript", SID, "--agent", "claude")
    assert result.exit_code == 0, result.stderr
    [path] = snapshots(env)
    assert path.name == TEIL1
    assert result.stdout.splitlines() == [
        str(transcripts_dir() / TEIL1)
    ] * 2
    before = path.read_bytes()
    again = invoke("transcript", SID, "--agent", "claude")
    assert again.exit_code == 0, again.stderr
    assert again.stdout == result.stdout
    assert snapshots(env) == [path]
    assert path.read_bytes() == before


def test_transcript_by_id_prints_one_path_per_part(env):
    two_parts(env)
    result = invoke("transcript", SID, "--agent", "claude")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == [
        str(transcripts_dir() / TEIL1),
        str(transcripts_dir() / TEIL2),
    ]


def test_list_shows_each_part_and_show_reads_the_listed_one(env):
    two_parts(env)
    listed = invoke("list", "--agent", "claude")
    assert listed.exit_code == 0, listed.stderr
    out = listed.stdout
    assert "nicht verwendbar" not in out
    newest, older = f"Teil 2 · {LATE}", f"Teil 1 · {EARLY}"
    assert out.index(newest) < out.index(older)
    assert out.count(SID) == 2
    expected = ("Frage Container", "Frage lokal")
    for number, (question, other) in enumerate(
        (expected, expected[::-1]), 1
    ):
        shown = invoke("show", "-n", str(number), "--agent", "claude")
        assert shown.exit_code == 0, shown.stderr
        assert question in shown.stdout
        assert other not in shown.stdout


def test_export_from_snapshot_keeps_project(env):
    two_parts(env)
    assert invoke("transcript", "--all").exit_code == 0
    _, second = snapshots(env)
    result = invoke(
        "export", "--snapshot", str(second), "--format", "jsonl"
    )
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout.splitlines()[0])["project"] == LATE


def test_export_by_id_of_single_source_writes_project(env):
    claude_part(env, "-workspace", "Frage", 0)
    result = invoke(
        "export", SID, "--agent", "claude", "--format", "jsonl"
    )
    assert result.exit_code == 0, result.stderr
    first = json.loads(result.stdout.splitlines()[0])
    assert first["project"] == "-workspace"


@pytest.mark.parametrize(
    "command",
    [("show",), ("export", "--format", "markdown")],
)
def test_show_and_export_by_id_refuse_parts_without_paths(env, command):
    two_parts(env)
    result = invoke(*command, SID, "--agent", "claude")
    assert result.exit_code == 1
    assert "2 Teilen" in result.stderr
    assert "session transcript" in result.stderr
    assert "--snapshot" in result.stderr
    assert str(env) not in result.stderr
    assert ".jsonl" not in result.stderr
    assert EARLY not in result.stderr and LATE not in result.stderr
    assert result.stdout == ""


def test_codex_id_in_two_day_folders_stays_ambiguous(env):
    rows = [codex.session_meta(CODEX_ID), *codex.dialog(1)]
    codex.write_session(env / "codex", CODEX_ID, rows)
    codex.write_session(env / "codex", CODEX_ID, rows, day="2026/09/18")
    by_id = invoke("transcript", CODEX_ID, "--agent", "codex")
    assert by_id.exit_code == 1
    assert "mehrdeutig" in by_id.stderr
    batch = invoke("transcript", "--all", "--agent", "codex")
    assert batch.exit_code == 1
    assert "mehrdeutig" in batch.stderr
    assert snapshots(env) == []
