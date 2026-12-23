"""Blindes Home: Überlagerung der Anmeldeordner und gekürzter
Claude-Zustand (ki_dev.agent_blind_home)."""

import json

import pytest

from ki_dev.agent_blind_home import KEEP, main

HOME = "/home/agent"


@pytest.fixture
def auth(tmp_path):
    """Anmelde-Home mit Verlauf, Anmeldedateien und rules-Ordnern."""
    root = tmp_path / "auth"
    for folder, names in {
        ".claude": ["history.jsonl", ".credentials.json"],
        ".codex": ["thread_history_1.sqlite", "auth.json"],
        ".gemini": ["oauth_creds.json"],
    }.items():
        (root / folder).mkdir(parents=True)
        for name in names:
            (root / folder / name).write_text("x")
    for folder in (".claude/projects", ".claude/rules", ".codex/rules",
                   ".codex/sessions", ".gemini/tmp", ".gemini/rules"):
        (root / folder).mkdir()
    link = root / ".claude/verlauf-link"
    link.symlink_to(root / ".claude/projects")
    return root


def overlay(capsys, root):
    assert main(["overlay", str(root)]) == 0
    agent = json.loads(capsys.readouterr().out)["services"]["agent"]
    tmpfs = [entry.split(":", 1)[0] for entry in agent["tmpfs"]]
    binds = {entry["target"]: entry for entry in agent["volumes"]}
    return tmpfs, binds


def test_overlay_masks_every_entry_outside_the_keep_list(capsys, auth):
    tmpfs, binds = overlay(capsys, auth)
    assert sorted(tmpfs) == [
        f"{HOME}/.claude/projects", f"{HOME}/.codex/sessions",
        f"{HOME}/.gemini/rules", f"{HOME}/.gemini/tmp",
    ]
    assert sorted(binds) == [
        f"{HOME}/.claude/history.jsonl",
        f"{HOME}/.claude/verlauf-link",
        f"{HOME}/.codex/thread_history_1.sqlite",
    ]
    for bind in binds.values():
        assert bind["source"] == "/dev/null"
        assert bind["bind"] == {"create_host_path": False}


def test_overlay_spares_keep_list_rules_and_absent_paths(capsys, auth):
    tmpfs, binds = overlay(capsys, auth)
    targets = [*tmpfs, *binds]
    for spared in (".claude/rules", ".codex/rules",
                   ".claude/.credentials.json", ".codex/auth.json",
                   ".gemini/oauth_creds.json"):
        assert f"{HOME}/{spared}" not in targets
    present = {
        f"{HOME}/{path.relative_to(auth)}"
        for folder in KEEP for path in (auth / folder).iterdir()
    }
    assert set(targets) <= present


def test_overlay_options_follow_compose_tmpfs(capsys, auth):
    assert main(["overlay", str(auth)]) == 0
    agent = json.loads(capsys.readouterr().out)["services"]["agent"]
    assert {entry.split(":", 1)[1] for entry in agent["tmpfs"]} == {
        "rw,nosuid,nodev,mode=1777"
    }


def test_overlay_fails_without_login_folder(auth):
    (auth / ".gemini/oauth_creds.json").unlink()
    for folder in ("tmp", "rules"):
        (auth / ".gemini" / folder).rmdir()
    (auth / ".gemini").rmdir()
    with pytest.raises(FileNotFoundError):
        main(["overlay", str(auth)])


def test_overlay_refuses_folder_with_colon(capsys, auth):
    (auth / ".claude/a:b").mkdir()
    assert main(["overlay", str(auth)]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "nicht verdeckbar" in captured.err


def test_overlay_escapes_dollar_for_compose(capsys, auth):
    (auth / ".claude/a$b").write_text("x")
    (auth / ".codex/c${d}").mkdir()
    tmpfs, binds = overlay(capsys, auth)
    assert f"{HOME}/.claude/a$$b" in binds
    assert f"{HOME}/.codex/c$${{d}}" in tmpfs
    for target in (*tmpfs, *binds):
        assert "$" not in target.replace("$$", "")


def test_claude_state_drops_project_history(capsys, tmp_path):
    source = tmp_path / ".claude.json"
    source.write_text(json.dumps({
        "projects": {"/w": {"lastSessionFirstPrompt": "geheim"}},
        "githubRepoPaths": {"o/r": ["/w"]},
        "oauthAccount": {"emailAddress": "a@b.invalid"},
        "hasCompletedOnboarding": True,
    }))
    assert main(["claude-state", str(source)]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "oauthAccount": {"emailAddress": "a@b.invalid"},
        "hasCompletedOnboarding": True,
    }


@pytest.mark.parametrize(("content", "message"), [
    ('{"projects": "geheim"', "kein gültiges JSON"),
    (b"\xff\xfe geheim", "kein gültiges JSON"),
    ('["geheim"]', "kein JSON-Objekt"),
])
def test_invalid_claude_state_fails_without_content(
    capsys, tmp_path, content, message,
):
    source = tmp_path / ".claude.json"
    if isinstance(content, bytes):
        source.write_bytes(content)
    else:
        source.write_text(content)
    assert main(["claude-state", str(source)]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert message in captured.err
    assert "geheim" not in captured.err
