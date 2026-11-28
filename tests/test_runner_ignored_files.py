"""Git-ignorierte Repo-Parameter aus ``[ignored_files]`` beim Start.

Echte Git-Repos in tmp_path, Ausschluss über ``.git/info/exclude``.
Typkonflikte und Symlinks prüfen auch einen Bau ohne Git-Repo: Die
Meldung muss den Konflikt nennen, nicht die Git-Prüfung.
"""

import json
import os
import subprocess

import pytest

from ki_dev.ops.context.guidelines_source import load_guidelines
from ki_dev.runner import ignored_files
from ki_dev.runner.ignored_files import (
    IgnoredFilesError,
    copy_ignored_files,
)
from ki_dev.runner.profile import ProfileError
from tests.handoff_fixtures import _git
from tests.test_runner_cli_package import invoke, profile
from tests.test_runner_cli_package import project as project
from tests.test_runner_cli_resume import start, store
from tests.test_runner_profile import BASE
from tests.test_runner_profile import profile as load_test_profile

CONFIG = ".ki-dev/config.toml"
CHECK = ".ki-dev/pruef/check.sh"


def _repo(path, exclude=".ki-dev/\n"):
    path.mkdir(exist_ok=True)
    _git(path, "init", "-q")
    _git(path, "config", "user.name", "test")
    _git(path, "config", "user.email", "test@example.invalid")
    (path / "README.md").write_text("x\n")
    _git(path, "add", "README.md")
    _git(path, "commit", "-q", "-m", "base")
    with (path / ".git/info/exclude").open("a") as stream:
        stream.write(exclude)
    return path


def _source(path):
    (path / ".ki-dev/pruef").mkdir(parents=True)
    (path / CONFIG).write_text("[x]\n")
    (path / CHECK).write_text("#!/bin/sh\nexit 0\n")
    (path / CHECK).chmod(0o755)
    return path


@pytest.fixture
def source(tmp_path):
    return _source(tmp_path / "quelle")


def _copy(source, build, *paths):
    values = {"source": str(source), "paths": [*paths] or [".ki-dev"]}
    return copy_ignored_files(values, build)


def _state(root):
    return {
        str(path.relative_to(root)): (
            path.read_bytes(), path.stat().st_mode,
            path.stat().st_mtime_ns,
        )
        for path in sorted(root.rglob("*")) if path.is_file()
    }


def _status(path):
    return subprocess.check_output(["git", "-C", str(path), "status",
                                    "--porcelain", "-uall"], text=True)


def test_without_table_nothing_is_touched(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("kein Git-Aufruf erwartet")

    monkeypatch.setattr(ignored_files, "run_git", forbidden)
    assert copy_ignored_files(None, tmp_path) == ()
    assert list(tmp_path.iterdir()) == []


def test_copy_keeps_executable_bit_source_and_build_only_files(
    tmp_path, source,
):
    build = _repo(tmp_path / "bau")
    (build / ".ki-dev").mkdir()
    (build / ".ki-dev/eigen.txt").write_text("nur im Bau\n")
    before = _state(source)
    copied = _copy(source, build)
    assert sorted(map(str, copied)) == [CONFIG, CHECK]
    assert os.access(build / CHECK, os.X_OK)
    assert (build / CONFIG).read_text() == "[x]\n"
    assert (build / ".ki-dev/eigen.txt").read_text() == "nur im Bau\n"
    assert _state(source) == before
    assert _status(build) == ""


def test_equal_targets_are_kept_and_second_copy_succeeds(
    tmp_path, source,
):
    build = _repo(tmp_path / "bau")
    _copy(source, build)
    # Wie bei Git zählt nur ausführbar oder nicht, nicht die umask.
    (build / CHECK).chmod(0o700)
    (build / CONFIG).chmod(0o600)
    before = _state(build)
    assert _copy(source, build) == ()
    assert _state(build) == before


@pytest.mark.parametrize("change", ["unignored", "tracked"])
def test_not_ignored_target_stops_before_any_copy(
    tmp_path, source, change,
):
    build = _repo(
        tmp_path / "bau",
        "/.ki-dev/pruef/\n" if change == "unignored" else ".ki-dev/\n",
    )
    if change == "tracked":
        (build / ".ki-dev").mkdir()
        (build / CONFIG).write_text("[x]\n")
        _git(build, "add", "-f", CONFIG)
        _git(build, "commit", "-q", "-m", "versioniert")
    with pytest.raises(IgnoredFilesError) as caught:
        _copy(source, build)
    assert str(caught.value) == (
        f"ignored_files.paths.0: {CONFIG}: im Bau nicht von Git "
        "ignoriert"
    )
    assert not (build / CHECK).exists()


@pytest.mark.parametrize(("content", "mode", "reason"), [
    ("[y]\n", 0o755, "Inhalt"),
    ("#!/bin/sh\nexit 0\n", 0o644, "Ausführungsbit"),
])
def test_differing_target_is_kept_and_stops_copy(
    tmp_path, source, content, mode, reason,
):
    build = _repo(tmp_path / "bau")
    (build / ".ki-dev/pruef").mkdir(parents=True)
    (build / CHECK).write_text(content)
    (build / CHECK).chmod(mode)
    before = _state(build)
    with pytest.raises(IgnoredFilesError) as caught:
        _copy(source, build)
    message = str(caught.value)
    assert message.startswith(
        f"ignored_files.paths.0: {CHECK}: {reason}"
    )
    assert content not in message
    assert _state(build) == before


def _dir_for_file(build):
    (build / CONFIG).mkdir(parents=True)
    return f"ignored_files.paths.0: {CONFIG}: Typkonflikt im Bau"


def _file_for_dir(build):
    (build / ".ki-dev").write_text("x")
    return "ignored_files.paths.0: .ki-dev: Typkonflikt im Bau"


def _file_for_nested_dir(build):
    (build / ".ki-dev").mkdir()
    (build / ".ki-dev/pruef").write_text("x")
    return "ignored_files.paths.0: .ki-dev/pruef: Typkonflikt im Bau"


def _target_link(build):
    (build / ".ki-dev/pruef").mkdir(parents=True)
    (build / CHECK).symlink_to(build.parent / "draussen" / "check.sh")
    return f"ignored_files.paths.0: {CHECK}: Symlink im Bau"


def _ancestor_link(build):
    (build / ".ki-dev").mkdir()
    (build.parent / "draussen").mkdir()
    (build / ".ki-dev/pruef").symlink_to(build.parent / "draussen")
    return "ignored_files.paths.0: .ki-dev/pruef: Symlink im Bau"


@pytest.mark.parametrize("git", [True, False])
@pytest.mark.parametrize("conflict", [
    _dir_for_file, _file_for_dir, _file_for_nested_dir,
    _target_link, _ancestor_link,
])
def test_build_conflict_stops_before_git_check(
    tmp_path, source, git, conflict,
):
    build = _repo(tmp_path / "bau") if git else tmp_path / "bau"
    build.mkdir(exist_ok=True)
    expected = conflict(build)
    with pytest.raises(IgnoredFilesError) as caught:
        _copy(source, build)
    assert str(caught.value) == expected
    assert not any((build / p).is_file() for p in (CONFIG, CHECK))
    outside = tmp_path / "draussen"
    assert not outside.exists() or list(outside.iterdir()) == []


@pytest.mark.parametrize(("link", "expected"), [
    (".ki-dev/pruef", ".ki-dev/pruef: Symlink in der Quelle"),
    (".ki-dev/pruef/check.sh",
     ".ki-dev/pruef/check.sh: Symlink in der Quelle"),
    (".ki-dev/pruef/lose", ".ki-dev/pruef/lose: Symlink in der Quelle"),
])
def test_source_symlink_stops_before_git_check(
    tmp_path, source, link, expected,
):
    target = source / link
    if target.exists():
        os.rename(target, tmp_path / "weg")
        target.symlink_to(tmp_path / "weg")
    else:
        target.symlink_to(tmp_path / "fehlt")
    build = tmp_path / "bau"
    build.mkdir()
    for paths in ([".ki-dev"], [link]):
        with pytest.raises(IgnoredFilesError) as caught:
            _copy(source, build, *paths)
        assert str(caught.value).endswith(expected)
        assert list(build.iterdir()) == []


@pytest.mark.parametrize(("case", "expected"), [
    ("source", "ignored_files.source: kein Ordner"),
    ("path",
     "ignored_files.paths.1: .ki-dev/fehlt: fehlt in der Quelle"),
    ("file", f"ignored_files.paths.1: {CONFIG}/x: fehlt in der Quelle"),
    ("same", "ignored_files.source: ist der Bau"),
    ("inside", "ignored_files.paths.0: .ki-dev: enthält den Bau"),
])
def test_invalid_source_stops_without_copy(
    tmp_path, source, case, expected,
):
    build = _repo(tmp_path / "bau")
    paths = {"path": [".ki-dev", ".ki-dev/fehlt"],
             "file": [".ki-dev", f"{CONFIG}/x"]}.get(case, [])
    origin = {
        "source": tmp_path / "nichts", "path": source, "same": build,
    }.get(case, source)
    if case == "inside":
        build = source / ".ki-dev/bau"
        build.mkdir()
    with pytest.raises(IgnoredFilesError) as caught:
        _copy(origin, build, *paths)
    assert str(caught.value) == expected
    assert not (build / CONFIG).exists()


def test_failed_git_check_differs_from_not_ignored(tmp_path, source):
    build = tmp_path / "bau"
    build.mkdir()
    with pytest.raises(IgnoredFilesError) as caught:
        _copy(source, build)
    message = str(caught.value)
    assert message.startswith(
        "ignored_files: Git-Prüfung fehlgeschlagen: "
    )
    assert "128" in message
    assert "nicht von Git ignoriert" not in message
    assert list(build.iterdir()) == []


@pytest.mark.parametrize(("table", "field"), [
    ('paths = ["/abs"]', "paths.0"),
    ('paths = [".ki-dev", "a/../b"]', "paths.1"),
    ('paths = ["."]', "paths.0"),
    ("paths = []", "paths"),
    ('paths = ["a", "a"]', "paths"),
    ('paths = ["a"]\nextra = 1', "extra"),
])
def test_invalid_table_names_field(tmp_path, table, field):
    text = f'{BASE}[ignored_files]\nsource = "~/q"\n{table}\n'
    pattern = rf"^ignored_files\.{field}: "
    with pytest.raises(ProfileError, match=pattern):
        load_test_profile(tmp_path, text)


def test_source_is_expanded_and_absolute(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    text = f'{BASE}[ignored_files]\nsource = "~/q"\npaths = [".k"]\n'
    assert load_test_profile(tmp_path, text).ignored_files == {
        "source": str((tmp_path / "q").resolve()), "paths": [".k"],
    }


@pytest.fixture
def build(tmp_path, project):
    """Haupt-Checkout, .ki-dev/ ausgeschlossen; Worktree als Bau."""
    with (project / ".git/info/exclude").open("a") as stream:
        stream.write(".ki-dev/\n")
    _git(project, "add", "pyproject.toml")
    _git(project, "commit", "-q", "-m", "profil")
    _git(project, "worktree", "add", "-q", str(tmp_path / "bau"))
    assert not (tmp_path / "bau/.ki-dev").exists()
    return tmp_path / "bau"


def _profile(tmp_path, project, build, table=True):
    path = profile(tmp_path, build, bound=1)
    if table:
        with path.open("a") as stream:
            stream.write(
                "[ignored_files]\n"
                f"source = {json.dumps(str(project))}\n"
                'paths = [".ki-dev"]\n'
            )
    return path


def test_start_copies_parameters_into_clean_worktree(
    tmp_path, project, build,
):
    path = _profile(tmp_path, project, build)
    before = _state(project / ".ki-dev")
    assert start(tmp_path, path)["status"] == "stopped"
    assert _state(project / ".ki-dev") == before
    assert (build / CONFIG).read_bytes() == before["config.toml"][0]
    assert load_guidelines(build)
    assert _status(build) == ""
    again = invoke(tmp_path, "start", "x-1", "--profile", str(path))
    assert again.exit_code == 0, again.output


def test_start_without_table_copies_nothing(tmp_path, project, build):
    result = invoke(
        tmp_path, "start", "x-1", "--profile",
        str(_profile(tmp_path, project, build, table=False)),
    )
    # Bisheriger Fehler: Leitlinien fehlen im Bau, Exit 1.
    assert result.exit_code == 1, result.output
    assert not (build / ".ki-dev").exists()


@pytest.mark.parametrize(("change", "expected"), [
    ("exclude", f"{CONFIG}: im Bau nicht von Git ignoriert"),
    ("git", "ignored_files: Git-Prüfung fehlgeschlagen"),
])
def test_failed_copy_stops_start_without_run(
    tmp_path, project, build, change, expected,
):
    if change == "exclude":
        (project / ".git/info/exclude").write_text("")
    else:
        (build / ".git").unlink()
    result = invoke(
        tmp_path, "start", "x-1", "--profile",
        str(_profile(tmp_path, project, build)), "--run-id", "r7",
    )
    assert result.exit_code == 2, result.output
    assert expected in result.output
    assert not (build / CONFIG).exists()
    assert not store(tmp_path).record_path.exists()


def test_resume_does_not_copy_again(tmp_path, project, build):
    path = _profile(tmp_path, project, build)
    start(tmp_path, path)
    (project / CONFIG).write_text("geändert\n")
    path.write_text(path.read_text().replace(
        "max_agent_calls = 1", "max_agent_calls = 6"
    ))
    result = invoke(tmp_path, "resume", "r7", "--profile", str(path))
    assert result.exit_code == 0, result.output
    assert (build / CONFIG).read_text() != "geändert\n"


def test_legacy_snapshot_without_table_resumes(
    tmp_path, project, build,
):
    start(tmp_path, _profile(tmp_path, project, build))
    record = store(tmp_path).load_record()
    del record["data"]["profile"]["ignored_files"]
    store(tmp_path).save_record(record)
    result = invoke(tmp_path, "resume", "r7")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == "stopped"


def test_resume_with_other_table_is_another_run(
    tmp_path, project, build,
):
    path = _profile(tmp_path, project, build)
    start(tmp_path, path)
    before = store(tmp_path).record_path.read_bytes()
    path.write_text(path.read_text().replace(
        '[".ki-dev"]', '[".ki-dev/config.toml"]'
    ))
    result = invoke(tmp_path, "resume", "r7", "--profile", str(path))
    assert result.exit_code == 2, result.output
    assert "ignored_files: anderer Lauf" in result.output
    assert store(tmp_path).record_path.read_bytes() == before
