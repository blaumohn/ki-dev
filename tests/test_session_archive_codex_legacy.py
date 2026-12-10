"""CLI-Nachweis: Codex-Sitzung im aelteren Format wird archiviert."""

import json

from typer.testing import CliRunner

from ki_dev.cli import app
from ki_dev.xdg_paths import transcripts_dir
from tests.codex_session_fixtures import (
    legacy_assistant,
    legacy_event,
    legacy_user,
    session_meta,
    write_session,
)

runner = CliRunner()
SID = "0199aaaa-bbbb-cccc-dddd-eeeeffff0001"


def snapshots(work):
    return sorted(transcripts_dir().glob("*.jsonl"))


def test_all_archives_legacy_session_once(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    codex = tmp_path / "codex"
    claude = tmp_path / "claude"
    codex.mkdir()
    claude.mkdir()
    monkeypatch.setenv("KI_DEV_CODEX_SESSIONS_DIR", str(codex))
    monkeypatch.setenv("KI_DEV_CLAUDE_SESSIONS_DIR", str(claude))
    monkeypatch.delenv("CODEX_HOME", raising=False)
    rows = [
        session_meta(SID, "2026-03-02T08:00:00Z"),
        legacy_user("Frage"),
        legacy_assistant("Zwischenstand"),
        legacy_assistant("Antwort"),
        legacy_event("task_complete"),
    ]
    write_session(codex, SID, rows)
    first = runner.invoke(app, ["session", "transcript", "--all"])
    assert first.exit_code == 0, first.stderr
    [saved] = snapshots(tmp_path)
    assert saved.name == "260302T08_codex_0199aaaa.jsonl"
    header = json.loads(saved.read_text().splitlines()[0])
    assert header["parser_version"] == "codex-legacy-1"
    again = runner.invoke(app, ["session", "transcript", "--all"])
    assert again.exit_code == 0, again.stderr
    assert snapshots(tmp_path) == [saved]
