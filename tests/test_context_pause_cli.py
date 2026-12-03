"""Pause an der Kontextgrenze: Profil, ``status`` und ``resume``."""

import json

import pytest

from ki_dev.runner.meter import Meter
from ki_dev.runner.profile import ProfileError
from tests.test_runner_cli_package import invoke, profile, writing_mock
from tests.test_runner_cli_package import project as project_fixture
from tests.test_runner_cli_resume import continued, start, store
from tests.test_runner_profile import BASE
from tests.test_runner_profile import profile as load


@pytest.fixture
def project(tmp_path, monkeypatch):
    return project_fixture.__wrapped__(tmp_path, monkeypatch)


def _paused(tmp_path, project, monkeypatch):
    """Die erste Messung des Workers liegt über seiner Grenze."""
    writing_mock(monkeypatch)
    pending = ["worker"]

    def measure(_meter, role, *_executors):
        if role in pending:
            pending.remove(role)
            return {"role": role, "context": 10**9}
        return None

    monkeypatch.setattr(Meter, "measure", measure)
    path = profile(tmp_path, project)
    assert start(tmp_path, path)["status"] == "context_paused"
    return path


def _status(tmp_path):
    result = invoke(tmp_path, "status", "r7")
    assert result.exit_code == 0, result.output
    return result.stdout


def test_note_and_status_name_resume_without_option(
    tmp_path, project, monkeypatch
):
    _paused(tmp_path, project, monkeypatch)
    command = "ki-dev -f implement resume r7"
    (note,) = (store(tmp_path).run_dir / "handoffs").glob("*.json")
    assert json.loads(note.read_text())["next"] == command
    status = _status(tmp_path)
    assert "context_paused" in status
    assert command in status
    assert f"{command} --" not in status


def test_answer_is_refused_and_record_unchanged(
    tmp_path, project, monkeypatch
):
    _paused(tmp_path, project, monkeypatch)
    before = store(tmp_path).load_record()

    result = invoke(
        tmp_path, "resume", "r7", "--answer", '{"event":"x"}'
    )

    assert result.exit_code != 0
    assert store(tmp_path).load_record() == before


def test_resume_with_higher_limit_keeps_the_renewal(
    tmp_path, project, monkeypatch
):
    path = _paused(tmp_path, project, monkeypatch)
    path.write_text(
        path.read_text().replace(
            "[worker]\n", "[worker]\nmax_context_tokens = 2000000000\n"
        )
    )

    continued(tmp_path, "--profile", str(path))

    record = store(tmp_path).load_record()
    assert (
        record["limits"]["role"]["worker"]["max_context_tokens"] > 10**9
    )
    assert record["context_pauses"]["worker"]["count"] == 1


def test_status_reads_runs_without_pauses(
    tmp_path, project, monkeypatch
):
    _paused(tmp_path, project, monkeypatch)
    record = store(tmp_path).load_record()
    del record["context_pauses"]
    store(tmp_path).save_record(record)

    assert "context_paused" in _status(tmp_path)


@pytest.mark.parametrize("value", ["-1", "1.5", '"zwei"', "true"])
def test_invalid_pause_count_names_the_field(tmp_path, value):
    text = BASE.replace(
        "[worker]\n", f"[worker]\nmax_context_pauses = {value}\n"
    )
    with pytest.raises(
        ProfileError, match=r"^worker\.max_context_pauses:"
    ):
        load(tmp_path, text)


@pytest.mark.parametrize(("text", "count"), [("", 2), ("0", 0)])
def test_pause_count_of_the_profile(tmp_path, text, count):
    line = f"max_context_pauses = {text}\n" if text else ""
    loaded = load(
        tmp_path, BASE.replace("[worker]\n", f"[worker]\n{line}")
    )
    assert (
        loaded.limits["role"]["worker"]["max_context_pauses"] == count
    )
