"""Startart im Snapshot-Kopf (``automatic``) und ihre Aussonderung."""

import json
from dataclasses import replace

import pytest
from typer.testing import CliRunner

from ki_dev.adapter.executors.session_transcript import TranscriptError
from ki_dev.adapter.executors.transcript import read_session_parts
from ki_dev.cli import app
from ki_dev.session_filter import with_automatic_parts
from ki_dev.session_snapshot import SnapshotContractError, read_snapshot
from ki_dev.session_snapshot_store import store_snapshot
from ki_dev.utterances import AUTOMATIC, UNREADABLE, read_utterances
from ki_dev.xdg_paths import transcripts_dir
from tests import claude_session_fixtures as claude
from tests.codex_session_fixtures import (
    dialog,
    session_meta,
    write_session,
)
from tests.utterance_fixtures import write_snapshot

runner = CliRunner()
EXEC = "0199aaaa-bbbb-cccc-dddd-eeeeffff0001"
SUBAGENT = "0199bbbb-bbbb-cccc-dddd-eeeeffff0002"
INTERACTIVE = "0199cccc-bbbb-cccc-dddd-eeeeffff0003"
SOURCES = {
    EXEC: "exec",
    SUBAGENT: {"subagent": {"other": "guardian"}},
    INTERACTIVE: "cli",
}
EXPECTED = {EXEC: True, SUBAGENT: True, INTERACTIVE: False}
SID_A = "aaaa1111-0000-4000-8000-000000000001"
SID_B = "bbbb2222-0000-4000-8000-000000000002"
OWN = "ich entscheide, wann der lauf anhaelt"


@pytest.fixture
def work(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    codex = tmp_path / "codex"
    claude = tmp_path / "claude"
    codex.mkdir()
    claude.mkdir()
    monkeypatch.setenv("KI_DEV_CODEX_SESSIONS_DIR", str(codex))
    monkeypatch.setenv("KI_DEV_CLAUDE_SESSIONS_DIR", str(claude))
    monkeypatch.delenv("CODEX_HOME", raising=False)
    for sid, source in SOURCES.items():
        meta = session_meta(sid, "2026-09-17T09:00:00Z")
        meta["payload"]["source"] = source
        write_session(codex, sid, [meta, *dialog(1)])
    return tmp_path


def invoke(*args):
    return runner.invoke(app, ["session", *args])


def header(path):
    with path.open(encoding="utf-8") as handle:
        return json.loads(handle.readline())


def flags(directory):
    return {
        header(path)["session_id"]: header(path)["automatic"]
        for path in sorted(directory.glob("*.jsonl"))
    }


@pytest.mark.parametrize("sid", list(SOURCES))
def test_single_snapshot_records_the_start_kind(work, sid):
    result = invoke("transcript", sid, "--agent", "codex")
    assert result.exit_code == 0, result.stderr
    path = work / result.stdout.strip()
    assert header(path)["automatic"] is EXPECTED[sid]
    assert read_snapshot(path).transcript.automatic is EXPECTED[sid]


def test_batch_snapshots_record_the_start_kind(work):
    result = invoke("transcript", "--all", "--include-tests")
    assert result.exit_code == 0, result.stderr
    assert flags(transcripts_dir()) == EXPECTED


def test_batch_without_tests_keeps_interactive_as_false(work):
    result = invoke(
        "transcript", "--since", "2026-09-01", "--dir", "neu"
    )
    assert result.exit_code == 0, result.stderr
    assert flags(work / "neu") == {INTERACTIVE: False}


@pytest.mark.parametrize("sid", list(SOURCES))
def test_jsonl_export_from_source_records_the_start_kind(work, sid):
    result = invoke(
        "export", "--format", "jsonl", sid, "--agent", "codex"
    )
    assert result.exit_code == 0, result.stderr
    first = json.loads(result.stdout.splitlines()[0])
    assert first["automatic"] is EXPECTED[sid]


def test_jsonl_export_by_number_records_the_start_kind(work):
    listed = invoke("export", "--format", "jsonl", "-n", "1")
    assert listed.exit_code == 0, listed.stderr
    assert (
        json.loads(listed.stdout.splitlines()[0])["automatic"] is False
    )
    every = [
        json.loads(
            invoke(
                "export",
                "--format",
                "jsonl",
                "-n",
                str(nr),
                "--include-tests",
            ).stdout.splitlines()[0]
        )
        for nr in (1, 2, 3)
    ]
    assert {h["session_id"]: h["automatic"] for h in every} == EXPECTED


def test_jsonl_export_of_a_snapshot_keeps_the_stored_value(tmp_path):
    path = write_snapshot(
        tmp_path,
        "261101T10_claude_aaaa1111.jsonl",
        SID_A,
        [OWN],
        automatic=True,
    )
    result = invoke(
        "export", "--format", "jsonl", "--snapshot", str(path)
    )
    assert result.exit_code == 0, result.stderr
    assert result.stdout.encode("utf-8") == path.read_bytes()


def drop_automatic(path):
    lines = path.read_text(encoding="utf-8").splitlines()
    first = json.loads(lines[0])
    del first["automatic"]
    lines[0] = json.dumps(first, ensure_ascii=False)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


@pytest.mark.parametrize("automatic", [True, False])
def test_snapshot_without_field_is_read_and_reused(tmp_path, automatic):
    old = write_snapshot(
        tmp_path, "261101T10_claude_aaaa1111.jsonl", SID_A, [OWN]
    )
    drop_automatic(old)
    before = old.read_bytes()
    stored = read_snapshot(old).transcript
    assert stored.automatic is None
    fresh = replace(stored, automatic=automatic)
    assert store_snapshot(fresh, None, tmp_path) == old
    assert old.read_bytes() == before
    assert [p.name for p in tmp_path.glob("*.jsonl")] == [old.name]


def test_automatic_messages_are_rejected_before_other_classes(tmp_path):
    write_snapshot(
        tmp_path,
        "261101T10_claude_aaaa1111.jsonl",
        SID_A,
        ["Schritt: implement\nBead: x-1", OWN],
        automatic=True,
    )
    write_snapshot(
        tmp_path,
        "261102T09_claude_bbbb2222.jsonl",
        SID_B,
        [OWN, "zweiter gedanke"],
        start="2026-11-02T09:00:00+00:00",
        automatic=False,
    )
    out, rejected = tmp_path / "out.jsonl", tmp_path / "rej.jsonl"
    result = invoke(
        "utterances",
        str(tmp_path),
        "--output",
        str(out),
        "--rejected",
        str(rejected),
    )
    assert result.exit_code == 0, result.stderr
    kept = [json.loads(line) for line in out.read_text().splitlines()]
    assert [u["text"] for u in kept] == [OWN, "zweiter gedanke"]
    assert all(u["also_in"] == [] for u in kept)
    reasons = [
        (r["id"], r["reason"])
        for r in map(json.loads, rejected.read_text().splitlines())
    ]
    assert reasons == [
        ("261101T10_aaaa1111#1", AUTOMATIC),
        ("261101T10_aaaa1111#3", AUTOMATIC),
    ]
    chars = len("Schritt: implement\nBead: x-1") + len(OWN)
    assert f"automatic 2 ({chars} Zeichen)" in result.stderr


def test_snapshot_without_field_is_not_automatic(tmp_path):
    path = write_snapshot(
        tmp_path, "261101T10_claude_aaaa1111.jsonl", SID_A, [OWN]
    )
    drop_automatic(path)
    corpus = read_utterances(tmp_path)
    assert [u.text for u in corpus.utterances] == [OWN]
    assert corpus.tallies()[AUTOMATIC].count == 0


@pytest.mark.parametrize("value", ["ja", 1, 0, [], {}])
def test_wrong_type_is_a_contract_violation_without_value(
    tmp_path, value
):
    good = write_snapshot(
        tmp_path, "261101T10_claude_aaaa1111.jsonl", SID_A, [OWN]
    )
    bad = write_snapshot(
        tmp_path,
        "261102T09_claude_bbbb2222.jsonl",
        SID_B,
        ["x"],
        start="2026-11-02T09:00:00+00:00",
    )
    lines = bad.read_text(encoding="utf-8").splitlines()
    first = json.loads(lines[0]) | {"automatic": value}
    bad.write_text(
        "\n".join([json.dumps(first), *lines[1:]]) + "\n",
        encoding="utf-8",
    )
    with pytest.raises(SnapshotContractError) as caught:
        read_snapshot(bad)
    message = str(caught.value)
    assert bad.name in message
    assert "automatic" in message
    assert "ja" not in message.replace(bad.name, "")
    corpus = read_utterances(tmp_path)
    assert good.exists()
    assert [u.text for u in corpus.utterances] == [OWN]
    assert [
        r.id for r in corpus.rejected if r.reason == UNREADABLE
    ] == [bad.name]


@pytest.mark.parametrize("configured", [True, False])
def test_exclude_cwd_from_the_configuration_decides(work, configured):
    sid = "0199dddd-bbbb-cccc-dddd-eeeeffff0004"
    meta = session_meta(sid, "2026-09-17T09:00:00Z")
    meta["payload"] |= {"source": "cli", "cwd": "/arbeit/x"}
    write_session(work / "codex", sid, [meta, *dialog(1)])
    if configured:
        (work / "pyproject.toml").write_text(
            '[tool.ki-dev.session]\nexclude_cwd = ["/arbeit/*"]\n',
            encoding="utf-8",
        )
    result = invoke("transcript", sid, "--agent", "codex")
    assert result.exit_code == 0, result.stderr
    path = work / result.stdout.strip()
    assert header(path)["automatic"] is configured


def test_newer_automatic_snapshot_supersedes_older_without_field(
    tmp_path,
):
    old = write_snapshot(
        tmp_path,
        "261101T10_claude_aaaa1111.jsonl",
        SID_A,
        [OWN, "nur die alte fassung"],
        parser_version="claude-dialog-1",
    )
    drop_automatic(old)
    write_snapshot(
        tmp_path,
        "261101T10_titel_aaaa1111.jsonl",
        SID_A,
        [f"{OWN} (neu geparst)"],
        parser_version="claude-dialog-2",
        automatic=True,
    )
    corpus = read_utterances(tmp_path)
    assert corpus.utterances == ()
    tallies = corpus.tallies()
    assert tallies["superseded"].count == 2
    assert tallies[AUTOMATIC].count == 1
    assert tallies["raw"].count == 3


def claude_part(projects, project, second, cwd):
    rows = claude.chain(
        [claude.human("Frage", cwd=cwd), claude.reply()],
        start_second=second,
    )
    claude.write_session(projects, claude.SESSION, rows, project)


def test_each_claude_part_records_its_own_start_kind(work):
    (work / "pyproject.toml").write_text(
        '[tool.ki-dev.session]\nexclude_cwd = ["/arbeit/*"]\n',
        encoding="utf-8",
    )
    claude_part(work / "claude", "-lokal", 0, "/home/x")
    claude_part(work / "claude", "-arbeit", 30, "/arbeit/x")
    result = invoke("transcript", claude.SESSION, "--agent", "claude")
    assert result.exit_code == 0, result.stderr
    first, second = (work / p for p in result.stdout.split())
    assert first.name.endswith("-teil1.jsonl")
    assert (header(first)["project"], header(first)["automatic"]) == (
        "-lokal",
        False,
    )
    assert (header(second)["project"], header(second)["automatic"]) == (
        "-arbeit",
        True,
    )


def test_part_without_source_is_an_error(work):
    claude_part(work / "claude", "-lokal", 0, "/home/x")
    [(transcript, part)] = read_session_parts("claude", claude.SESSION)
    assert part is None
    with pytest.raises(TranscriptError) as caught:
        with_automatic_parts([(transcript, 2)], ())
    assert caught.value.problems == (
        "Quelle der Sitzung nicht mehr auffindbar",
    )
