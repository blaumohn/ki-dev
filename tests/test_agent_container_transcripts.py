"""Transkripte des Hosts: Standardmount (compose.transcripts.yaml)."""
# ruff: noqa: F811

import sys

from tests.test_agent_container import (  # noqa: F401
    _worktree,
    compose_files,
    sandbox,
)

DEFAULT = ".local/share/ki-dev/transcripts"


def transcripts_file(sandbox):
    return str(sandbox.repo / "compose.transcripts.yaml")


def make_dir(path):
    path.mkdir(parents=True)
    return path


def started_with(sandbox, folder):
    args = sandbox.logged("args")
    assert transcripts_file(sandbox) in compose_files(args)
    assert sandbox.logged("transcripts") == [str(folder)]
    return args


def started_without(sandbox):
    args = sandbox.logged("args")
    assert transcripts_file(sandbox) not in compose_files(args)
    assert sandbox.logged("transcripts") == ["<unset>"]


def test_existing_folder_is_added_in_compose_mode(sandbox):
    folder = make_dir(sandbox.auth / DEFAULT)
    sandbox.run("-m", "devkit", "run", "true")
    args = started_with(sandbox, folder)
    assert args[-1] == "true"


def test_existing_folder_is_added_in_workdir_mode(sandbox, tmp_path):
    folder = make_dir(sandbox.auth / DEFAULT)
    _, bau = _worktree(tmp_path)
    sandbox.run("--workdir", str(bau), "run", "true")
    args = started_with(sandbox, folder)
    volumes = [args[i + 1] for i, arg in enumerate(args) if arg == "-v"]
    assert not [v for v in volumes if str(folder) in v]


def test_missing_folder_adds_nothing(sandbox):
    sandbox.run(
        "-m", "devkit", "run", "true",
        env={"KI_DEV_AGENT_TRANSCRIPTS": str(sandbox.auth)},
    )
    started_without(sandbox)


def test_absolute_xdg_data_home_is_used(sandbox, tmp_path):
    make_dir(sandbox.auth / DEFAULT)
    folder = make_dir(tmp_path / "daten/ki-dev/transcripts")
    sandbox.run(
        "-m", "devkit", "run", "true",
        env={"XDG_DATA_HOME": str(tmp_path / "daten")},
    )
    started_with(sandbox, folder)


def test_relative_xdg_data_home_falls_back_to_home(sandbox):
    make_dir(sandbox.repo / "relativ/ki-dev/transcripts")
    folder = make_dir(sandbox.auth / DEFAULT)
    sandbox.run(
        "-m", "devkit", "run", "true", env={"XDG_DATA_HOME": "relativ"}
    )
    started_with(sandbox, folder)


def test_home_decides_not_the_auth_home(sandbox, tmp_path):
    other = tmp_path / "andere-anmeldung"
    for name in (".claude", ".codex", ".gemini"):
        make_dir(other / name)
    make_dir(other / DEFAULT)
    sandbox.run(
        "-m", "devkit", "run", "true",
        env={"KI_DEV_AGENT_AUTH_HOME": str(other)},
    )
    started_without(sandbox)


def test_failed_path_query_stops_before_docker(sandbox):
    make_dir(sandbox.auth / DEFAULT)
    sandbox.add_executable(
        sandbox.repo / ".venv/bin/python",
        'case "$*" in *ki_dev.xdg_paths*) exit 1 ;; esac\n'
        f'exec "{sys.executable}" "$@"',
    )
    _, _, stderr = sandbox.run(
        "-m", "devkit", "run", "true", retcode=1
    )
    assert "ki_dev.xdg_paths" in stderr
    assert not (sandbox.log / "args").exists()


def test_file_instead_of_folder_adds_nothing(sandbox):
    path = sandbox.auth / DEFAULT
    path.parent.mkdir(parents=True)
    path.write_text("")
    sandbox.run("-m", "devkit", "run", "true")
    started_without(sandbox)
