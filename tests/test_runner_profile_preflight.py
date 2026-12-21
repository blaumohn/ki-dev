"""Profiltabelle [preflight]: Laden, Fehler und Wiederherstellung."""

import json

import pytest

from ki_dev.run_store import RunStore
from ki_dev.runner import resume
from ki_dev.runner.profile import ProfileError, load_profile
from tests.test_runner_cli_package import (  # noqa: F401
    invoke,
    profile,
    project,
    writing_mock,
)

BASE = (
    'workdir = "."\naccess_profile = "write"\n'
    '[finalization]\ntarget_workdir = "."\n'
    'target_ref = "refs/heads/main"\ncommit_message = "Fertig"\n'
)


def _load(tmp_path, extra=""):
    path = tmp_path / "profile.toml"
    path.write_text(BASE + extra, encoding="utf-8")
    return load_profile(path)


def test_without_table_parallel_is_one(tmp_path):
    assert _load(tmp_path).preflight_parallel == 1


def test_empty_table_keeps_default(tmp_path):
    assert _load(tmp_path, "[preflight]\n").preflight_parallel == 1


def test_parallel_from_toml_file(tmp_path):
    loaded = _load(tmp_path, "[preflight]\nparallel = 3\n")
    assert loaded.preflight_parallel == 3


@pytest.mark.parametrize("value", ["0", "2.0", '"2"', "true"])
def test_invalid_parallel_names_field_path(tmp_path, value):
    with pytest.raises(ProfileError, match=r"^preflight\.parallel: "):
        _load(tmp_path, f"[preflight]\nparallel = {value}\n")


def test_unknown_key_is_named(tmp_path):
    with pytest.raises(ProfileError, match=r"^preflight\.workers: "):
        _load(tmp_path, "[preflight]\nparallel = 2\nworkers = 2\n")


@pytest.fixture
def restored(tmp_path, project, monkeypatch):  # noqa: F811
    """Startet einen Lauf, der an max_agent_calls hält, und liefert
    die Profile, die resume danach an die Ausführung übergibt."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    writing_mock(monkeypatch)
    seen = []
    original = resume.apply

    def spy(current, overrides):
        seen.append(current)
        return original(current, overrides)

    monkeypatch.setattr(resume, "apply", spy)

    def run(extra="", edit=None, changed=None):
        path = profile(tmp_path, project, bound=1)
        base = path.read_text()
        path.write_text(base + extra)
        started = invoke(tmp_path, "start", "x-1", "--profile",
                         str(path), "--run-id", "r7")
        assert started.exit_code == 0, started.output
        assert json.loads(started.stdout)["status"] == "stopped"
        store = RunStore(tmp_path / "runs", "r7")
        record = store.load_record()
        if edit is not None:
            edit(record["data"]["profile"])
            store.save_record(record)
        args = ()
        if changed is not None:
            path.write_text(base + changed)
            args = ("--profile", str(path))
        result = invoke(tmp_path, "resume", "r7", *args)
        assert result.exit_code == 0, result.output
        return seen, store.load_record()["data"]["profile"]

    return run


def test_resume_restores_old_run_without_field_serially(restored):
    def drop(stored):
        assert stored["preflight_parallel"] == 1
        del stored["preflight_parallel"]

    seen, _ = restored(edit=drop)
    assert [item.preflight_parallel for item in seen] == [1]


def test_resume_restores_stored_parallel(restored):
    seen, stored = restored("[preflight]\nparallel = 3\n")
    assert stored["preflight_parallel"] == 3
    assert [item.preflight_parallel for item in seen] == [3]


def test_resume_with_profile_adopts_changed_parallel(restored):
    seen, stored = restored("[preflight]\nparallel = 3\n",
                            changed="[preflight]\nparallel = 2\n")
    assert stored["preflight_parallel"] == 2
    assert [item.preflight_parallel for item in seen] == [2]
