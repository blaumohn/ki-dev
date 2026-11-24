"""``ki-dev session utterances``: Ausgabe und Fehlerpfade."""

from __future__ import annotations

import json

from typer.testing import CliRunner

from ki_dev.cli import app
from tests.utterance_fixtures import write_snapshot

SID = "aaaa1111-0000-4000-8000-000000000001"
NAME = "261101T10_claude_aaaa1111.jsonl"
SECRET = "geheimer satz des menschen"
runner = CliRunner()


def invoke(tmp_path, directory):
    output = tmp_path / "out.jsonl"
    rejected = tmp_path / "rejected.jsonl"
    result = runner.invoke(
        app,
        [
            "session",
            "utterances",
            str(directory),
            "--output",
            str(output),
            "--rejected",
            str(rejected),
        ],
    )
    return result, output, rejected


def snapshots(tmp_path, texts):
    directory = tmp_path / "snapshots"
    directory.mkdir()
    path = write_snapshot(directory, NAME, SID, texts)
    return directory, path


def test_writes_utterances_rejected_and_a_summary(tmp_path):
    directory, _ = snapshots(
        tmp_path, ["Schritt: implement\nBead: x-1", SECRET]
    )
    result, output, rejected = invoke(tmp_path, directory)
    assert result.exit_code == 0, result.stderr
    [line] = output.read_text(encoding="utf-8").splitlines()
    assert json.loads(line) == {
        "id": "261101T10_aaaa1111#3",
        "session": "aaaa1111",
        "time": "2026-11-01T10:03:00+00:00",
        "file": NAME,
        "position": 3,
        "source": "transcript",
        "text": SECRET,
        "also_in": [],
    }
    [flow] = rejected.read_text(encoding="utf-8").splitlines()
    assert json.loads(flow)["reason"] == "flow"
    assert "utterances 1 (26 Zeichen)" in result.stderr
    assert "raw 2 (" in result.stderr
    assert result.stdout == ""


def test_line_without_json_exits_with_file_and_line(tmp_path):
    directory, path = snapshots(tmp_path, [SECRET])
    lines = path.read_text(encoding="utf-8").splitlines()
    lines[1] = "{kaputt"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    result, output, rejected = invoke(tmp_path, directory)
    assert result.exit_code != 0
    assert f"{NAME}: Zeile 2 ist kein JSON" in result.stderr
    assert not output.exists()
    assert not rejected.exists()


def test_line_without_text_exits_with_file_and_line(tmp_path):
    directory, path = snapshots(tmp_path, [SECRET, "noch etwas"])
    lines = path.read_text(encoding="utf-8").splitlines()
    message = json.loads(lines[3])
    del message["text"]
    lines[3] = json.dumps(message)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    result, output, rejected = invoke(tmp_path, directory)
    assert result.exit_code != 0
    assert NAME in result.stderr
    assert "Zeile 4" in result.stderr
    assert SECRET not in result.stderr
    assert not output.exists()
    assert not rejected.exists()


def test_existing_output_is_left_unchanged(tmp_path):
    directory, _ = snapshots(tmp_path, [SECRET])
    output = tmp_path / "out.jsonl"
    output.write_bytes(b"vorher\n")
    result, output, rejected = invoke(tmp_path, directory)
    assert result.exit_code != 0
    assert "out.jsonl existiert bereits" in result.stderr
    assert output.read_bytes() == b"vorher\n"
    assert not rejected.exists()


def test_existing_rejected_file_writes_no_output(tmp_path):
    directory, _ = snapshots(tmp_path, [SECRET])
    (tmp_path / "rejected.jsonl").write_bytes(b"vorher\n")
    result, output, rejected = invoke(tmp_path, directory)
    assert result.exit_code != 0
    assert not output.exists()
    assert rejected.read_bytes() == b"vorher\n"


def test_same_file_for_both_outputs_writes_nothing(tmp_path):
    directory, _ = snapshots(tmp_path, [SECRET])
    target = tmp_path / "beide.jsonl"
    result = runner.invoke(
        app,
        [
            "session",
            "utterances",
            str(directory),
            "--output",
            str(target),
            "--rejected",
            str(target),
        ],
    )
    assert result.exit_code != 0
    assert "mehrfach angegeben" in result.stderr
    assert not target.exists()
