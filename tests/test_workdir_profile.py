"""``workdir init`` schreibt das Profil zum Arbeitsordner."""
# ruff: noqa: F811

import json
from pathlib import Path

import pytest
from plumbum import local
from typer.testing import CliRunner

from ki_dev import workdir_cli
from ki_dev.cli import app
from ki_dev.runner.profile import load_profile
from tests.test_workdir_init import bd, git  # noqa: F401

USER_PROFILE = """\
# Rollen – vom Anwender
preflight = { parallel = 2 }

[worker]
executor = "mock"
answers = ['{"event":"done"}']

[flow_limits]
changes_rounds = 2  # Kommentar ohne Zeilenende"""
SPECIAL = 'Zeile "eins"\nzwei \\ \t\x7f – ü 😀'


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "anwender.toml"
    path.write_text(USER_PROFILE, encoding="utf-8")
    return path


def init(target, *options, title="Probe"):
    return CliRunner().invoke(
        app,
        [
            "workdir", "init", str(target), f"--bead-title={title}",
            *map(str, options),
        ],
    )


def with_profile(source, out):
    return "--profile-from", source, "--profile-out", out


def files_below(root):
    return {
        path: path.read_bytes() if path.is_file() else None
        for path in root.rglob("*")
    }


def test_first_branch_is_main_despite_user_setting(
    tmp_path, bd, git_identity
):
    with git_identity.open("a") as config:
        config.write("[init]\n\tdefaultBranch = trunk\n")
    target = tmp_path / "fall"

    result = init(target)

    assert result.exit_code == 0, result.output
    assert git(target, "symbolic-ref", "HEAD") == "refs/heads/main"
    branches = git(target, "branch", "--format=%(refname)")
    assert branches == "refs/heads/main"


@pytest.mark.parametrize(
    ("options", "access"),
    [
        ([], "write"),
        (["--access-profile", "read"], "read"),
        (["--access-profile", "host"], "host"),
    ],
)
def test_profile_extends_unchanged_user_text(
    tmp_path, bd, source, options, access
):
    target, out = tmp_path / "fall", tmp_path / "fall.toml"

    result = init(target, *with_profile(source, out), *options)

    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines() == [
        "Vorgang: fall-abc", f"Pfad: {target}", f"Profil: {out}",
    ]
    profile = load_profile(out)
    assert profile.workdir == target
    assert profile.access_profile == access
    assert profile.finalization == {
        "target_workdir": str(target),
        "target_ref": "refs/heads/main",
        "commit_message": "Probe",
    }
    assert profile.roles["worker"]["answers"] == ['{"event":"done"}']
    assert profile.limits["flow"] == {"changes_rounds": 2}
    text = out.read_text(encoding="utf-8")
    assert text.startswith("workdir = ")
    before, _, after = text.partition(USER_PROFILE)
    assert "access_profile = " in before
    assert after.startswith("\n\n[finalization]\n")


def test_user_text_keeps_its_line_endings(tmp_path, bd, source):
    text = USER_PROFILE.replace("\n", "\r\n").encode() + b"\r\n"
    source.write_bytes(text)
    out = tmp_path / "fall.toml"

    result = init(tmp_path / "fall", *with_profile(source, out))

    assert result.exit_code == 0, result.output
    assert text in out.read_bytes()
    assert load_profile(out).preflight_parallel == 2


def test_special_characters_survive_in_title_and_path(
    tmp_path, bd, source
):
    target, out = tmp_path / SPECIAL, tmp_path / "fall.toml"

    result = init(
        target, *with_profile(source, out), "--prefix=fall", "--json",
        title=SPECIAL,
    )

    assert result.exit_code == 0, result.output
    profile = load_profile(out)
    assert profile.workdir == target
    assert profile.finalization["target_workdir"] == str(target)
    assert profile.finalization["commit_message"] == SPECIAL
    assert json.loads(result.stdout)["path"] == str(target)


def test_path_without_unicode_is_rejected_before_creation(
    tmp_path, bd, source
):
    before = files_below(tmp_path)
    out = tmp_path / "fall.toml"

    result = init(tmp_path / "fall\udcff", *with_profile(source, out))

    assert result.exit_code == 1
    assert "kein gültiges Unicode" in result.stderr
    assert files_below(tmp_path) == before


@pytest.mark.parametrize("profile", [True, False])
def test_json_is_the_only_output(tmp_path, bd, source, profile):
    target, out = tmp_path / "fall", tmp_path / "fall.toml"
    options = with_profile(source, out) if profile else ()

    result = init(target, *options, "--json")

    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == {
        "bead": "fall-abc",
        "path": str(target),
        "profile": str(out) if profile else None,
    }


def test_output_without_new_options_is_unchanged(tmp_path, bd):
    target = tmp_path / "fall"

    result = init(target)

    assert result.exit_code == 0, result.output
    assert result.stdout == f"Vorgang: fall-abc\nPfad: {target}\n"


def test_relative_profile_target_is_reported_absolute(
    tmp_path, bd, source, monkeypatch
):
    target = tmp_path / "fall"
    target.mkdir()
    monkeypatch.chdir(target)

    result = init(
        ".", *with_profile("../anwender.toml", "../fall.toml"), "--json"
    )

    assert result.exit_code == 0, result.output
    out = Path(json.loads(result.stdout)["profile"])
    assert out == tmp_path / "fall.toml"
    assert load_profile(out).workdir == target


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        (b'workdir = "/x"\n', "workdir nicht nennen"),
        (b'"access_profile" = "read"\n', "access_profile nicht nennen"),
        (b"[finalization]\n", "finalization nicht nennen"),
        (b"[finalization.x]\n", "finalization nicht nennen"),
        (b"geheim = \n", "kein gültiges TOML"),
        (b'x = "\xff"\n', "kein gültiges TOML"),
        (None, "nicht lesbar"),
    ],
)
def test_unusable_user_profile_leaves_nothing(
    tmp_path, bd, source, content, reason
):
    if content is None:
        source.unlink()
    else:
        source.write_bytes(content)
    before = files_below(tmp_path)

    result = init(
        tmp_path / "fall", *with_profile(source, tmp_path / "fall.toml")
    )

    assert result.exit_code == 1
    assert str(source) in result.stderr
    assert reason in result.stderr
    assert "geheim" not in result.output
    assert files_below(tmp_path) == before


def test_own_keys_are_allowed_below_top_level(tmp_path, bd, source):
    source.write_text('[params.worker]\nworkdir = "x"\n')
    out = tmp_path / "fall.toml"

    result = init(tmp_path / "fall", *with_profile(source, out))

    assert result.exit_code == 0, result.output
    assert out.exists()


@pytest.mark.parametrize(
    ("out", "reason"),
    [
        ("belegt.toml", "besteht schon"),
        ("fehlt/../belegt.toml", "besteht schon"),
        ("verweis.toml", "besteht schon"),
        ("neu/fall", "liegt im Zielordner"),
        ("neu/fall/profil.toml", "liegt im Zielordner"),
        ("neu", "Elternordner des Ziels"),
        ("fehlt/profil.toml", "Elternordner des Profilziels fehlt"),
    ],
)
def test_unusable_profile_target_leaves_nothing(
    tmp_path, bd, source, out, reason
):
    (tmp_path / "belegt.toml").write_text("bestehend")
    (tmp_path / "verweis.toml").symlink_to(tmp_path / "nirgends")
    before = files_below(tmp_path)

    result = init(
        tmp_path / "neu/fall", *with_profile(source, tmp_path / out)
    )

    assert result.exit_code == 1
    assert reason in result.stderr
    assert files_below(tmp_path) == before


def test_profile_target_in_existing_empty_folder_is_rejected(
    tmp_path, bd, source
):
    target = tmp_path / "fall"
    target.mkdir()

    result = init(target, *with_profile(source, target / "p.toml"))

    assert result.exit_code == 1
    assert "liegt im Zielordner" in result.stderr
    assert not list(target.iterdir())


@pytest.mark.parametrize("command", ["init", "create"])
def test_bd_failure_leaves_neither_profile_nor_folder(
    tmp_path, bd, source, command
):
    before = files_below(tmp_path)

    with local.env(BD_STUB_FAILS=command):
        result = init(
            tmp_path / "fall",
            *with_profile(source, tmp_path / "fall.toml"),
        )

    assert result.exit_code == 1
    assert f"bd {command}" in result.stderr
    assert files_below(tmp_path) == before


@pytest.mark.parametrize("existing", [True, False])
def test_publish_failure_removes_created_profile(
    tmp_path, bd, source, monkeypatch, existing
):
    target, out = tmp_path / "fall", tmp_path / "fall.toml"
    if existing:
        target.mkdir()
    before = files_below(tmp_path)
    seen = []

    def fail(path, _destination):
        # Das Profil liegt vor, bevor der Ordner sichtbar wird.
        seen.append(load_profile(out).workdir)
        raise OSError("Umbenennen gescheitert")

    monkeypatch.setattr(Path, "rename", fail)
    result = init(target, *with_profile(source, out))

    assert result.exit_code == 1
    assert "Umbenennen gescheitert" in result.stderr
    assert seen == [target]
    assert files_below(tmp_path) == before


def test_profile_created_meanwhile_is_kept(
    tmp_path, bd, source, monkeypatch
):
    target, out = tmp_path / "fall", tmp_path / "fall.toml"
    copy_inputs = workdir_cli._copy_inputs

    def occupy(repo, files):
        copy_inputs(repo, files)
        out.write_text("fremd")

    monkeypatch.setattr(workdir_cli, "_copy_inputs", occupy)
    result = init(target, *with_profile(source, out))

    assert result.exit_code == 1
    assert str(out) in result.stderr
    assert out.read_text() == "fremd"
    assert not target.exists()


@pytest.mark.parametrize(
    "options",
    [
        ["--profile-from", "anwender.toml"],
        ["--profile-out", "fall.toml"],
        ["--access-profile", "write"],
        ["--profile-out", "fall.toml", "--access-profile", "read"],
    ],
)
def test_incomplete_profile_options_are_rejected(
    tmp_path, bd, source, options
):
    before = files_below(tmp_path)

    result = init(tmp_path / "fall", *options)

    assert result.exit_code == 1
    assert "--profile-from und --profile-out" in result.stderr
    assert files_below(tmp_path) == before
