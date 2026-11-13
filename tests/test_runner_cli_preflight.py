"""Prüfsteuerung bei resume: Optionen, Bericht und Aufruffehler."""

import pytest

from ki_dev.adapter.manual import Inbox, ManualRelay
from ki_dev.adapter.mock import MockAnswers
from ki_dev.adapter.registry import executor_specs
from ki_dev.ops.checks import preflight
from ki_dev.ops.checks.preflight_config import CommandResult, report_of
from ki_dev.runner import cli
from tests.test_runner_cli_package import (
    invoke,
    profile,
    writing_mock,
)
from tests.test_runner_cli_package import (
    project as project_fixture,
)
from tests.test_runner_cli_resume import start, store


@pytest.fixture
def project(tmp_path, monkeypatch):
    return project_fixture.__wrapped__(tmp_path, monkeypatch)


@pytest.fixture
def halted(tmp_path, project, monkeypatch):
    calls = writing_mock(monkeypatch)
    ask = MockAnswers.ask
    blocked = True

    def worker(self, request):
        if blocked:
            raise OSError("Pause vor der Bearbeitung")
        return ask(self, request)

    monkeypatch.setattr(MockAnswers, "ask", worker)
    factory = cli.executors

    def agents(config, run_store, **kwargs):
        result = factory(config, run_store, **kwargs)
        # Am Review warten: Teilläufe erlauben keinen PASS.
        result["review"] = ManualRelay(
            Inbox(run_store.run_dir / "review-inbox"),
            "review", executor_specs()["inbox"],
        )
        return result

    monkeypatch.setattr(cli, "executors", agents)
    path = profile(tmp_path, project)
    assert start(tmp_path, path)["status"] == "stopped"
    assert not calls
    blocked = False
    commands = []

    def check(root, spec):
        assert root == project
        commands.append(spec)
        return CommandResult(
            spec.name, spec.argv, "pass", 0, "ok", False,
            added=spec.added,
        )

    monkeypatch.setattr(preflight, "_run_command", check)
    return calls, commands


def report(tmp_path):
    return store(tmp_path).load_record()["data"]["report"]


def test_resume_skip_is_stored_and_reported(tmp_path, halted):
    calls, commands = halted
    result = invoke(tmp_path, "resume", "r7", "--preflight-skip",
                    "profile-unit=nur Doku")
    assert result.exit_code == 0, result.output
    assert len(calls) == 1
    assert commands == []
    data = store(tmp_path).load_record()["data"]
    assert data["preflight"] == {
        "extra": {}, "skip": {"profile-unit": "nur Doku"},
    }
    assert data["resumptions"][-1]["preflight"] == data["preflight"]
    item, = report(tmp_path)["commands"]
    assert item["name"] == "profile-unit"
    assert item["status"] == "skipped"
    assert item["omitted"] is True
    assert item["skip_reason"] == "nur Doku"
    assert "ausgelassen per --preflight-skip" in item["bounded_detail"]
    assert report_of(report(tmp_path)).partial is True


def test_resume_args_reach_command_and_report(tmp_path, halted):
    calls, commands = halted
    result = invoke(tmp_path, "resume", "r7", "--preflight-args",
                    'profile-unit=-k "ein Test"')
    assert result.exit_code == 0, result.output
    assert len(calls) == 1
    spec, = commands
    assert spec.argv[-2:] == ("-k", "ein Test")
    assert spec.added == ("-k", "ein Test")
    assert report_of(report(tmp_path)).partial is True
    assert report(tmp_path)["commands"][0]["added"] == [
        "-k", "ein Test",
    ]
    assert store(tmp_path).load_record()["data"]["preflight"] == {
        "extra": {"profile-unit": ["-k", "ein Test"]}, "skip": {},
    }


def test_resume_without_options_keeps_full_preflight(tmp_path, halted):
    calls, commands = halted
    result = invoke(tmp_path, "resume", "r7")
    assert result.exit_code == 0, result.output
    assert len(calls) == 1
    spec, = commands
    assert spec.name == "profile-unit"
    assert spec.added == ()
    assert spec.skip_reason is None
    assert report_of(report(tmp_path)).partial is False
    assert report(tmp_path)["commands"][0]["status"] == "pass"


@pytest.mark.parametrize("options, message", [
    (["--preflight-skip", "unknown=x"],
     "keine konfigurierte Prüfung"),
    (["--preflight-args", "unknown=-x"],
     "keine konfigurierte Prüfung"),
    (["--preflight-skip", "profile-unit"], "erwartet NAME=GRUND"),
    (["--preflight-skip", "profile-unit="], "einzeilig, nichtleer"),
    (["--preflight-args", "profile-unit='"], "Quoting unvollständig"),
    (["--preflight-args", "profile-unit="], "ARGS ist leer"),
    (["--preflight-args", "profile-unit=-x",
      "--preflight-skip", "profile-unit=x"], "zugleich"),
    (["--preflight-skip", "profile-unit=x",
      "--preflight-skip", "profile-unit=y"], "mehrfach angegeben"),
])
def test_invalid_options_before_agent_or_command(
    tmp_path, halted, options, message,
):
    calls, commands = halted
    before = store(tmp_path).record_path.read_bytes()
    result = invoke(tmp_path, "resume", "r7", *options)
    assert result.exit_code == 2, result.output
    assert "Aufruf ungültig:" in result.output
    assert message in result.output
    assert calls == []
    assert commands == []
    assert store(tmp_path).record_path.read_bytes() == before


def test_resume_uses_project_checks_without_profile_tests(
    tmp_path, project, halted,
):
    calls, commands = halted
    record = store(tmp_path).load_record()
    record["data"]["profile"]["tests"] = []
    store(tmp_path).save_record(record)
    result = invoke(tmp_path, "resume", "r7", "--preflight-skip",
                    "unit=Projektprüfung")
    assert result.exit_code == 0, result.output
    assert len(calls) == 1
    assert commands == []
    assert report(tmp_path)["commands"][0]["name"] == "unit"
    assert report(tmp_path)["commands"][0]["status"] == "skipped"
