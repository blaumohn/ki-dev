"""Modellzeile in show und Markdown-Export: fehlende, nicht erfasste
und vorhandene Angabe unterscheidbar."""

import json
from dataclasses import replace

import pytest
from typer.testing import CliRunner

from ki_dev.adapter.executors import codex_transcript
from ki_dev.cli import app
from ki_dev.session_snapshot import serialize_snapshot
from ki_dev.session_view import model_usage_line
from tests import claude_session_fixtures as claude
from tests.codex_session_fixtures import dialog, jsonl, session_meta

runner = CliRunner()
SID = "0199aaaa-bbbb-cccc-dddd-eeeeffff0001"


def codex_transcript_of():
    meta = session_meta(SID, "2026-10-02T14:05:00Z")
    data = jsonl([meta, *dialog(2)]).encode("utf-8")
    return codex_transcript.transcript_from_bytes(SID, data)


def claude_with_pairs():
    no_effort = claude.reply()
    del no_effort["effort"]
    no_model = claude.reply()
    del no_model["message"]["model"]
    return claude.extract(
        claude.chain(
            [
                claude.human(),
                claude.reply(message_id="m1"),
                claude.reply(message_id="m1"),
                claude.human(),
                claude.reply(message_id="m2"),
                claude.human(),
                no_effort,
                claude.human(),
                no_model,
            ]
        )
    )


def snapshot(tmp_path, transcript, *, recorded=True):
    path = tmp_path / "s.jsonl"
    path.write_bytes(
        serialize_snapshot(
            transcript, None, model_usage_recorded=recorded
        )
    )
    return path


def flat(text):
    return " ".join(text.split())


def session(*args):
    result = runner.invoke(app, ["session", *args])
    assert result.exit_code == 0, result.stderr
    return result.stdout


def show(path):
    return flat(session("show", "--snapshot", str(path)))


# --- model_usage_line ---


def test_line_distinguishes_missing_unrecorded_and_empty():
    transcript = codex_transcript_of()
    assert model_usage_line(transcript, False) == (
        "Modelle: Angabe fehlt (älterer Snapshot)"
    )
    assert model_usage_line(transcript, True) == (
        "Modelle: vom Anbieter nicht erfasst"
    )
    empty = replace(transcript, model_usage=())
    assert model_usage_line(empty, True) == (
        "Modelle: keine Modellantwort"
    )


def test_line_names_pairs_effort_gap_and_missing_metadata():
    assert model_usage_line(claude_with_pairs(), True) == (
        "Modelle: claude-test Stärke fehlt ×1, claude-test high ×2"
        " · 1 Zeilen ohne Modellangabe"
    )


# --- show und Export ---


@pytest.mark.parametrize(
    "recorded, usage, expected",
    [
        (False, None, "Modelle: Angabe fehlt (älterer Snapshot)"),
        (True, None, "Modelle: vom Anbieter nicht erfasst"),
        (True, (), "Modelle: keine Modellantwort"),
    ],
)
def test_show_names_the_state_of_the_model_usage(
    tmp_path, recorded, usage, expected
):
    transcript = replace(codex_transcript_of(), model_usage=usage)
    path = snapshot(tmp_path, transcript, recorded=recorded)
    assert expected in show(path)


def test_show_without_model_usage_key_says_missing(tmp_path):
    path = snapshot(tmp_path, codex_transcript_of())
    header, *rest = path.read_text().splitlines()
    meta = json.loads(header)
    del meta["model_usage"]
    path.write_text("\n".join([json.dumps(meta), *rest]) + "\n")
    assert "Modelle: Angabe fehlt (älterer Snapshot)" in show(path)


def test_show_lists_pairs_and_missing_metadata(tmp_path):
    out = show(snapshot(tmp_path, claude_with_pairs()))
    assert (
        "Modelle: claude-test Stärke fehlt ×1, claude-test high ×2"
        " · 1 Zeilen ohne Modellangabe"
    ) in out


def test_markdown_export_has_the_same_line_as_show(tmp_path):
    transcript = claude_with_pairs()
    path = snapshot(tmp_path, transcript)
    markdown = session(
        "export", "--format", "markdown", "--snapshot", str(path)
    )
    line = model_usage_line(transcript, True)
    assert f"_{line}_" in markdown.splitlines()
    assert line in show(path)


def test_jsonl_export_of_old_snapshot_has_no_model_usage_key(tmp_path):
    path = snapshot(tmp_path, codex_transcript_of(), recorded=False)
    exported = session("export", "--format", "jsonl", "--snapshot",
                       str(path))
    header = json.loads(exported.splitlines()[0])
    assert "model_usage" not in header
    assert exported.encode("utf-8") == path.read_bytes()
