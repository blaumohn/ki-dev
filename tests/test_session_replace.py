"""Gleicher Stand: vorhandenen Snapshot um neue Metadaten ergänzen
statt eine zweite Datei anzulegen; Abweichungen melden."""

import json
from dataclasses import replace
from functools import partial
from pathlib import Path, PurePath

import pytest
from typer.testing import CliRunner

from ki_dev import session_snapshot_store
from ki_dev.adapter.executors.claude_transcript import PARSER_VERSION
from ki_dev.cli import app
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.context.source_bead import SourceBead
from ki_dev.ops.context.source_refs import ResolvedRef, resolve_refs
from ki_dev.session_snapshot import SnapshotError, read_snapshot
from ki_dev.session_snapshot_store import store_snapshot
from ki_dev.transcript_files import session_snapshots
from ki_dev.xdg_paths import transcripts_dir
from tests import claude_session_fixtures as claude
from tests import codex_session_fixtures as codex

runner = CliRunner()
SID8 = claude.SESSION[:8]
OLD_PARSER = "claude-dialog-2"
CODEX_ID = "0199aaaa-bbbb-cccc-dddd-eeeeffff0001"
# Einmal erzeugt: jeder Aufruf von reply() vergibt eine neue message.id.
ROWS = claude.dialog()


def current(project="-workspace", automatic=False):
    transcript = claude.extract(ROWS)
    return replace(transcript, project=project, automatic=automatic)


def rows_of(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def write_rows(path, rows):
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))


def make_old(path, **header_changes):
    """Snapshot wie vor klm4: claude-dialog-2, ohne model_usage."""
    header, *messages = rows_of(path)
    header["parser_version"] = OLD_PARSER
    del header["model_usage"]
    for key, value in header_changes.items():
        if value is None:
            header.pop(key, None)
        else:
            header[key] = value
    write_rows(path, [header, *messages])
    return path.read_bytes()


def files(directory):
    return sorted(directory.iterdir())


# --- [real] Ersetzen über den echten Claude-Parser ---


def test_old_snapshot_is_supplemented_in_place(tmp_path):
    path = store_snapshot(current(), "Planung", tmp_path)
    make_old(path)
    old_rows = rows_of(path)

    again = store_snapshot(current(), "Planung", tmp_path)

    assert again == path
    assert files(tmp_path) == [path]
    header, *messages = rows_of(path)
    assert messages == old_rows[1:]
    assert header["title"] == "Planung"
    assert header["parser_version"] == PARSER_VERSION
    assert header["model_usage"] == [
        {"model": "claude-test", "effort": "high", "responses": 2}
    ]
    assert read_snapshot(path).model_usage_recorded


def test_old_source_key_resolves_to_the_supplemented_file(tmp_path):
    transcript = current()
    path = store_snapshot(transcript, None, tmp_path)
    make_old(path)
    store_snapshot(current(), None, tmp_path)
    key = f"claude:{SID8}:{transcript.source_digest}:{OLD_PARSER}"
    base = PurePath("/empfaenger/transcripts")

    [resolved] = resolve_refs(
        BeadInput(id="x-1", source_refs=["bd:k7qz#L2"]),
        read_source={"x-k7qz": SourceBead("quelle", SID8, key)}.get,
        snapshots=partial(session_snapshots, tmp_path),
        display_base=base,
    )

    assert resolved == ResolvedRef(
        "bd:k7qz#L2", base / path.name, (2, 2)
    )


# --- Store ---


def test_nothing_new_writes_nothing(tmp_path, monkeypatch):
    path = store_snapshot(current(), "T", tmp_path)
    before = path.stat().st_mtime_ns

    def no_write(*_args):
        raise AssertionError("kein Schreibversuch erwartet")

    monkeypatch.setattr(session_snapshot_store.os, "replace", no_write)
    monkeypatch.setattr(session_snapshot_store.os, "link", no_write)
    assert store_snapshot(current(), "T", tmp_path) == path
    assert path.stat().st_mtime_ns == before


def test_missing_model_usage_key_alone_is_supplemented(tmp_path):
    path = store_snapshot(current(), "T", tmp_path)
    header, *messages = rows_of(path)
    del header["model_usage"]
    write_rows(path, [header, *messages])

    store_snapshot(current(), "T", tmp_path)

    assert "model_usage" in rows_of(path)[0]


def test_other_title_changes_neither_name_nor_title(tmp_path):
    path = store_snapshot(current(), "Planung", tmp_path)
    make_old(path)

    assert store_snapshot(current(), "Anders", tmp_path) == path

    assert files(tmp_path) == [path]
    assert read_snapshot(path).title == "Planung"


@pytest.mark.parametrize(
    "stored, expected",
    [
        ({"project": "-alt", "automatic": True}, ("-alt", True)),
        ({"project": None, "automatic": None}, (None, None)),
    ],
)
def test_stored_project_and_automatic_are_kept(
    tmp_path, stored, expected
):
    path = store_snapshot(current(), None, tmp_path)
    make_old(path, **stored)

    store_snapshot(current("-neu", automatic=False), None, tmp_path)

    kept = read_snapshot(path).transcript
    assert (kept.project, kept.automatic) == expected
    assert kept.parser_version == PARSER_VERSION


def test_other_digest_gets_its_own_file(tmp_path):
    path = store_snapshot(current(), None, tmp_path)
    before = make_old(path)
    other = claude.extract(claude.dialog(3))

    new = store_snapshot(other, None, tmp_path)

    assert new != path
    assert new.name.endswith(f"-{other.source_digest[:8]}.jsonl")
    assert path.read_bytes() == before


def test_several_files_of_one_state_are_named_not_touched(tmp_path):
    path = store_snapshot(current(), None, tmp_path)
    make_old(path)
    twin = tmp_path / f"{path.stem}-abcdef12.jsonl"
    twin.write_bytes(path.read_bytes())
    before = {p: p.read_bytes() for p in files(tmp_path)}

    with pytest.raises(SnapshotError) as caught:
        store_snapshot(current(), None, tmp_path)

    message = str(caught.value)
    assert path.name in message and twin.name in message
    assert "nicht ersetzt" in message
    assert {p: p.read_bytes() for p in files(tmp_path)} == before


def test_failed_replace_keeps_the_old_file(tmp_path, monkeypatch):
    path = store_snapshot(current(), None, tmp_path)
    before = make_old(path)

    def broken(*_args):
        raise OSError("voll")

    monkeypatch.setattr(session_snapshot_store.os, "replace", broken)
    with pytest.raises(SnapshotError, match="nicht ablegbar"):
        store_snapshot(current(), None, tmp_path)

    assert files(tmp_path) == [path]
    assert path.read_bytes() == before


# --- --all ---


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


def archive_all():
    return runner.invoke(app, ["session", "transcript", "--all"])


def add_codex(work: Path) -> None:
    meta = codex.session_meta(CODEX_ID, "2026-09-17T09:00:00Z")
    codex.write_session(
        work / "codex", CODEX_ID, [meta, *codex.dialog(1)]
    )


def test_all_without_raw_file_keeps_the_snapshot(env):
    path = store_snapshot(current(), None, transcripts_dir())
    before = make_old(path)
    add_codex(env)

    result = archive_all()

    assert result.exit_code == 0, result.stderr
    assert path.read_bytes() == before
    assert len(files(transcripts_dir())) == 2


def test_all_reports_a_deviation_and_stores_the_rest(env):
    claude.write_session(env / "claude", claude.SESSION, ROWS)
    add_codex(env)
    path = store_snapshot(current(), None, transcripts_dir())
    header, *messages = rows_of(path)
    messages[0]["text"] = "veraendert"
    write_rows(path, [header, *messages])
    before = path.read_bytes()

    result = archive_all()

    assert result.exit_code == 1
    assert (
        f"claude {claude.SESSION}: {path.name}: Nachrichtenzeilen "
        "weichen ab; nicht ersetzt"
    ) in result.stderr
    assert path.read_bytes() == before
    [stored] = result.stdout.splitlines()
    assert read_snapshot(Path(stored)).transcript.agent == "codex"
