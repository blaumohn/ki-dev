"""CLI-Nachweis: nicht-interaktive Sitzungen ohne Menscheingabe."""

import pytest
from typer.testing import CliRunner

from ki_dev.cli import app
from ki_dev.xdg_paths import transcripts_dir
from tests import claude_session_fixtures as claude
from tests.codex_session_fixtures import (
    dialog,
    session_meta,
    write_session,
)

runner = CliRunner()
SID = "0199aaaa-bbbb-cccc-dddd-eeeeffff0001"
OTHER = "0199bbbb-bbbb-cccc-dddd-eeeeffff0002"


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


def codex_session(root, sid, source):
    meta = session_meta(sid, "2026-09-17T09:00:00Z")
    meta["payload"]["source"] = source
    write_session(root, sid, [meta, *dialog(1)])


def snapshots(work):
    return sorted(transcripts_dir().glob("*.jsonl"))


def archive(*args):
    return runner.invoke(app, ["session", "transcript", *args])


def test_noninteractive_sessions_are_hidden_from_list_and_archive(
    env,
):
    work, codex, projects = env
    codex_session(codex, SID, "cli")
    codex_session(codex, OTHER, "exec")
    sdk = claude.human(
        "Antworte nur mit OK", turnOrigin="sdk", promptSource="sdk"
    )
    del sdk["origin"]
    claude.write_session(
        projects, claude.SESSION, claude.chain([sdk, claude.reply()])
    )
    listed = runner.invoke(app, ["session", "list"])
    assert listed.exit_code == 0, listed.stderr
    assert SID in listed.stdout
    assert OTHER not in listed.stdout
    assert claude.SESSION not in listed.stdout
    result = archive("--all")
    assert result.exit_code == 0, result.stderr
    names = [path.name for path in snapshots(work)]
    assert names == ["260917T09_codex_0199aaaa.jsonl"]
    everything = runner.invoke(
        app, ["session", "list", "--include-tests"]
    )
    assert OTHER in everything.stdout
    assert claude.SESSION in everything.stdout
    result = archive("--all", "--include-tests")
    # Die SDK-Sitzung erreicht den Export; dessen Dialogprüfung lehnt
    # sie als Sammelfehler ab, die exec-Sitzung wird archiviert.
    assert result.exit_code == 1
    assert claude.SESSION in result.stderr
    assert len(snapshots(work)) == 2
