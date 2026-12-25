"""Arbeitsordner über die öffentliche CLI anlegen."""

import json
import os
import shutil
import subprocess
import sys
import tomllib
from textwrap import dedent

import pytest
import yaml
from plumbum import local
from typer.testing import CliRunner

from ki_dev import workdir_cli
from ki_dev.cli import app
from ki_dev.flow.model import load_flow
from ki_dev.handoff.setup_check import check_setup

runner = CliRunner()


def git(repo, *args):
    return subprocess.check_output(
        ["git", "-C", str(repo), *args],
        text=True,
    ).strip()


@pytest.fixture
def bd(tmp_path, monkeypatch, git_identity):
    stub = tmp_path / "bd"
    stub.write_text(
        f"#!{sys.executable}\n"
        + dedent("""\
        import json
        import os
        import subprocess
        import sys
        import time
        from pathlib import Path

        command, *args = sys.argv[1:]
        store = Path(os.environ["BEADS_DIR"])
        assert store == Path.cwd() / ".beads"
        if os.environ.get("BD_STUB_FAILS") == command:
            print("vertraulicher Inhalt", file=sys.stderr)
            sys.exit(8)
        if command == "init":
            assert "--non-interactive" in args
            prefix, = (x.split("=", 1)[1] for x in args
                       if x.startswith("--prefix="))
            store.mkdir()
            (store / "prefix").write_text(prefix)
            for path in (
                "AGENTS.md", "CLAUDE.md", ".claude/settings.json",
                ".codex/config.toml", ".agents/skills/beads/SKILL.md",
                ".cursor/rules/beads.mdc",
            ):
                file = Path(path)
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text("Beads-Anleitung")
            subprocess.check_call([
                "git", "config", "--local", "core.hooksPath",
                ".beads/hooks",
            ])
            if os.environ.get("BD_STUB_COMMITS"):
                subprocess.check_call(["git", "add", "--all"])
                subprocess.check_call(
                    ["git", "commit", "-qm", "bd init"]
                )
        elif command == "config":
            action, _, key, value = args
            assert action == "set"
            with (store / "config.yaml").open("a") as config:
                config.write(f"{key}: {value}\\n")
        elif command == "create":
            if os.environ.get("BD_STUB_HANGS"):
                time.sleep(30)
            assert "--json" in args
            status = args[args.index("--status") + 1]
            title, = (x.split("=", 1)[1] for x in args
                      if x.startswith("--title="))
            text, = (x.split("=", 1)[1] for x in args
                     if x.startswith("--description="))
            bead = dict(id=(store / "prefix").read_text() + "-abc",
                        title=title, description=text, status=status)
            with (store / "issue.json").open("x") as saved:
                json.dump(bead, saved)
            output = json.dumps(bead, ensure_ascii=False)
            raw = output.encode("utf-8")
            if os.environ.get("BD_STUB_INVALID_UTF8"):
                raw += bytes([255])
            sys.stdout.buffer.write(raw)
        else:
            sys.exit(2)
        """)
    )
    stub.chmod(0o755)
    path = f"{tmp_path}{os.pathsep}{os.environ['PATH']}"
    monkeypatch.setenv("PATH", path)
    monkeypatch.chdir(tmp_path)
    with local.env(PATH=path, GIT_CONFIG_GLOBAL=str(git_identity)):
        yield


@pytest.mark.parametrize("bd_commits", [True, False])
def test_builds_repository_with_open_bead_and_untracked_copies(
    tmp_path,
    bd,
    bd_commits,
):
    target = tmp_path / "datenlauf"
    if bd_commits:
        target.mkdir()
    question = tmp_path / "question.txt"
    question.write_bytes(b"vertraulicher Inhalt\r\n")
    recording = tmp_path / "ton.wav"
    recording.write_bytes(b"\x00\xff\x0a")

    with local.env(BD_STUB_COMMITS="1" if bd_commits else ""):
        result = runner.invoke(
            app,
            [
                "workdir",
                "init",
                str(target),
                "--bead-title",
                "Namen prüfen",
                "--copy",
                str(question),
                "--copy",
                str(recording),
            ],
        )

    assert result.exit_code == 0, result.output
    assert "datenlauf-abc" in result.stdout
    assert str(target) in result.stdout
    assert "vertraulicher Inhalt" not in result.output
    assert not (target / "pyproject.toml").exists()
    assert git(target, "rev-list", "--count", "HEAD") == "2"
    assert git(target, "log", "-1", "--format=%s", "HEAD^") == "Basis"
    assert git(target, "config", "--local", "user.name") == "test"
    assert git(target, "config", "--local", "user.email") == (
        "test@example.invalid"
    )
    keys = git(target, "config", "--local", "--name-only", "--list")
    assert "core.hookspath" not in keys.lower().splitlines()
    for name in [
        "AGENTS.md",
        "CLAUDE.md",
        ".claude",
        ".codex",
        ".agents",
        ".cursor",
    ]:
        assert not (target / name).exists()
        assert not git(target, "ls-tree", "HEAD", "--", name)
    assert json.loads((target / ".beads/issue.json").read_text()) == {
        "id": "datenlauf-abc",
        "title": "Namen prüfen",
        "description": "Namen prüfen",
        "status": "open",
    }
    untracked = git(
        target,
        "ls-files",
        "--others",
        "--exclude-standard",
    ).splitlines()
    for source in (question, recording):
        assert source.name in untracked
        copied = target / source.name
        assert copied.read_bytes() == source.read_bytes()


def test_sets_configured_handoff_limit_and_prefix(tmp_path, bd):
    target = tmp_path / "Daten mit Leerzeichen"
    result = runner.invoke(
        app,
        [
            "workdir",
            "init",
            str(target),
            "--bead-title=-Spiegel",
            "--handoff-max-chars",
            "12000",
            "--prefix",
            "stimme",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "stimme-abc" in result.stdout
    config = tomllib.loads(git(target, "show", "HEAD^:pyproject.toml"))
    handoff = config["tool"]["ki-dev"]["handoff"]
    assert handoff["base_max_chars"] == 12000
    issue = json.loads((target / ".beads/issue.json").read_text())
    assert issue["title"] == "-Spiegel"


def test_rejects_nonempty_target_without_modifying_it(tmp_path):
    target = tmp_path / "vorhanden"
    target.mkdir()
    data = target / "vorhanden.txt"
    data.write_bytes(b"bestehend")

    result = runner.invoke(
        app,
        [
            "workdir",
            "init",
            str(target),
            "--bead-title",
            "Namen prüfen",
        ],
    )

    assert result.exit_code != 0
    assert str(target) in result.stderr
    assert list(target.iterdir()) == [data]
    assert data.read_bytes() == b"bestehend"


def test_missing_input_leaves_target_uncreated(tmp_path):
    target = tmp_path / "datenlauf"
    missing = tmp_path / "question.txt"
    result = runner.invoke(
        app,
        [
            "workdir",
            "init",
            str(target),
            "--bead-title",
            "Namen prüfen",
            "--copy",
            str(missing),
        ],
    )

    assert result.exit_code != 0
    assert str(missing) in result.stderr
    assert not target.exists()


@pytest.mark.parametrize(
    ("command", "label"),
    [("create", "bd create"), ("config", "bd config set")],
)
def test_bd_failure_keeps_target_empty_and_hides_process_output(
    tmp_path, bd, command, label,
):
    target = tmp_path / "datenlauf"
    target.mkdir()
    args = ["workdir", "init", str(target), "--bead-title", "Probe"]
    with local.env(BD_STUB_FAILS=command):
        result = runner.invoke(app, args)

    assert result.exit_code != 0
    assert f"{label}: Exitstatus 8" in result.stderr
    assert "vertraulicher Inhalt" not in result.output
    assert not list(target.iterdir())


@pytest.mark.parametrize(
    ("setting", "message"),
    [
        ("BD_STUB_INVALID_UTF8", "kein gültiges UTF-8"),
        ("BD_STUB_HANGS", "Zeitgrenze"),
    ],
)
def test_bd_response_failure_keeps_target_uncreated(
    tmp_path, monkeypatch, bd, setting, message,
):
    target = tmp_path / "datenlauf"
    if setting == "BD_STUB_HANGS":
        monkeypatch.setattr(workdir_cli, "_BD_TIMEOUT", 1)
    args = ["workdir", "init", "datenlauf", "--bead-title", "Probe"]
    with local.env({setting: "1"}):
        result = runner.invoke(app, args)

    assert result.exit_code != 0
    assert "bd create" in result.stderr
    assert message in result.stderr
    assert not target.exists()


def test_bd_start_failure_keeps_target_uncreated(tmp_path, bd):
    target = tmp_path / "datenlauf"
    (tmp_path / "bd").write_text("#!/nicht/vorhanden/python\n")

    args = ["workdir", "init", str(target), "--bead-title", "Probe"]
    result = runner.invoke(app, args)

    assert result.exit_code != 0
    assert "bd init: Prozessstart fehlgeschlagen" in result.stderr
    assert not target.exists()


def test_keeps_surrounding_repo_and_store_unchanged(tmp_path, bd):
    git(tmp_path, "init", "--quiet")
    before = (tmp_path / ".git/config").read_bytes()
    store = tmp_path / ".beads"
    store.mkdir()
    args = ["workdir", "init", "datenlauf", "--bead-title", "Probe"]
    with local.env(
        GIT_DIR=str(tmp_path / ".git"),
        GIT_WORK_TREE=str(tmp_path),
        BEADS_DIR=str(store),
    ):
        result = runner.invoke(app, args)

    assert result.exit_code == 0, result.output
    assert (tmp_path / ".git/config").read_bytes() == before
    assert not list(store.iterdir())
    assert "datenlauf-abc" in result.stdout


def test_initializes_current_empty_directory(tmp_path, monkeypatch, bd):
    target = tmp_path / "datenlauf"
    target.mkdir()
    monkeypatch.chdir(target)
    inode = target.stat().st_ino

    result = runner.invoke(
        app, ["workdir", "init", ".", "--bead-title", "Probe"],
    )

    assert result.exit_code == 0, result.output
    assert target.stat().st_ino == inode
    assert git(target, "rev-list", "--count", "HEAD") == "2"


@pytest.mark.skipif(shutil.which("bd") is None, reason="bd fehlt")
@pytest.mark.parametrize(
    ("options", "description"),
    [
        ([], "-Titel"),
        (["--bead-description="], "-Titel"),
        (["--bead-description=- eins\n\nzwei\n"], "- eins\n\nzwei\n"),
    ],
    ids=["ohne", "leer", "gesetzt"],
)
def test_real_bd_folder_passes_setup_check(
    tmp_path, monkeypatch, git_identity, options, description,
):
    target = tmp_path / "datenlauf"
    env = {
        "HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "xdg"),
        "BEADS_DIR": "", "BEADS_DB": "", "BD_DB": "",
        "GIT_CONFIG_GLOBAL": str(git_identity),
    }
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    args = ["workdir", "init", str(target), "--bead-title=-Titel"]
    # Plumbum führt seine eigene Umgebung neben ``os.environ``.
    with local.env(**env):
        result = runner.invoke(app, [*args, *options])
        assert result.exit_code == 0, result.output
        for flow in ("investigate", "implement", "materialize"):
            check_setup(load_flow(flow), target, has_tests=True)
        issue, = json.loads(local["bd"].run(
            ["list", "--json"], cwd=target, timeout=60,
        )[1])

    assert issue["title"] == "-Titel"
    assert issue["description"] == description
    guidelines = git(target, "show", "HEAD^:.ki-dev/config.toml")
    assert tomllib.loads(guidelines) == {"guidelines": {"sources": []}}
    committed = git(target, "show", "HEAD:.beads/config.yaml")
    beads = yaml.safe_load(committed)
    assert beads["lint"]["max-chars"] == dict.fromkeys(
        ("description", "design", "acceptance_criteria", "notes"), 4000,
    )
    assert beads["validation"]["max-chars"] == "error"
    assert not git(target, "status", "--short", "--untracked-files=no")
