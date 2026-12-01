"""Bau-Vorbereitung aus ``[[prepare]]``: Start, Fehlschlag, resume.

Kein Docker: ``run_cli_turn`` des Container-Prozesses ist gefälscht,
der Agentenaufruf ist der aufzeichnende Mock aus den CLI-Tests.
"""

import json

import pytest

from ki_dev.adapter.executors import TurnResult, TurnStatus
from ki_dev.adapter.executors import container as container_module
from ki_dev.adapter.mock import MockAnswers
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner.prepare import PrepareError, prepare_run
from ki_dev.runner.profile import ProfileError
from tests.test_container_process import _result
from tests.test_runner_cli_package import invoke, writing_mock
from tests.test_runner_cli_package import project as project
from tests.test_runner_cli_resume import start, store
from tests.test_runner_container import _profile
from tests.test_runner_profile import BASE
from tests.test_runner_profile import profile as load_test_profile

pytestmark = pytest.mark.usefixtures("image_present")

NPM = ["npm", "ci"]
MAKE = ["make", "deps"]


def _failed(status, code=None, output="", error=None):
    return TurnResult(status, code, output, "", (), 0.0, error)


@pytest.fixture
def log(tmp_path, monkeypatch):
    """Launcher- und Agentenaufrufe in einer gemeinsamen Reihenfolge.

    ``log.outcome`` legt je Befehl (Tupel der argv) das Ergebnis fest;
    ``"visibility"`` gilt für die Sichtbarkeitsprüfung.
    """
    (tmp_path / "agent-container").touch()
    seen = Log()
    writing_mock(monkeypatch)
    ask = MockAnswers.ask

    def agent(self, request):
        seen.append(("agent",))
        return ask(self, request)

    def run(argv, **kwargs):
        if argv[1] == "stop":
            return _result()
        command = tuple(argv[argv.index("run") + 1:])
        if command[0] == "test":
            return seen.outcome.get("visibility", _result())
        seen.append((
            "launch", command, argv[argv.index("--workdir") + 1],
            kwargs["env"]["KI_DEV_AGENT_IMAGE"],
        ))
        return seen.outcome.get(command, _result(stdout="bestanden"))

    monkeypatch.setattr(MockAnswers, "ask", agent)
    monkeypatch.setattr(container_module, "run_cli_turn", run)
    return seen


class Log(list):
    def __init__(self):
        super().__init__()
        self.outcome = {}

    def commands(self):
        return [item[1] for item in self if item[0] == "launch"]


def _prepared(tmp_path, project, *commands, image="x:1"):
    path = _profile(tmp_path, project, image)
    with path.open("a") as stream:
        for argv, timeout in commands:
            stream.write(f"[[prepare]]\nargv = {json.dumps(argv)}\n")
            if timeout is not None:
                stream.write(f"timeout_s = {timeout}\n")
    return path


def _start(tmp_path, path):
    return invoke(tmp_path, "start", "x-1", "--profile", str(path),
                  "--run-id", "r7")


def test_start_prepares_in_order_before_first_agent_call(
    tmp_path, project, log,
):
    path = _prepared(tmp_path, project, (NPM, None), (MAKE, 30))
    assert start(tmp_path, path)["status"] == "stopped"
    assert log[:2] == [
        ("launch", tuple(argv), str(project.resolve()), "x:1")
        for argv in (NPM, MAKE)
    ]
    assert log[2] == ("agent",)
    assert store(tmp_path).load_record()["data"]["profile"][
        "prepare"
    ] == [{"argv": NPM, "timeout_s": 360.0},
          {"argv": MAKE, "timeout_s": 30}]


def test_start_without_prepare_calls_no_process_before_agent(
    tmp_path, project, log,
):
    assert start(
        tmp_path, _profile(tmp_path, project, "x:1")
    )["status"] == "stopped"
    assert log[0] == ("agent",)
    assert NPM not in [list(item) for item in log.commands()]


def test_without_commands_no_process_is_called(tmp_path):
    def forbidden(*args, **kwargs):
        raise AssertionError("kein Prozessaufruf erwartet")

    prepare_run(RunStore(tmp_path, "r1"), forbidden, [], tmp_path)
    prepare_run(RunStore(tmp_path, "r1"), None, [], tmp_path)


def test_commands_without_process_are_rejected(tmp_path):
    with pytest.raises(ValueError, match="prepare"):
        prepare_run(RunStore(tmp_path, "r1"), None,
                    [{"argv": NPM, "timeout_s": 1.0}], tmp_path)


@pytest.mark.parametrize(("outcome", "visibility", "expected"), [
    (_failed(TurnStatus.NONZERO_EXIT, 3, "lade\nnpm ERR! fehlt"), False,
     "prepare.0: exit=3: npm ci\nlade\nnpm ERR! fehlt"),
    (_result(TurnStatus.TIMEOUT, error="Zeit"), False,
     "prepare.0: Zeitgrenze 360 s: npm ci\nZeit"),
    (_failed(TurnStatus.START_ERROR, error="npm fehlt"), False,
     "prepare.0: Startfehler: npm ci\nnpm fehlt"),
    (_failed(TurnStatus.NONZERO_EXIT, 1), True,
     "prepare.0: Startfehler: npm ci\nArbeitsordner"),
])
def test_failed_prepare_stops_start_without_agent_or_record(
    tmp_path, project, log, outcome, visibility, expected,
):
    log.outcome["visibility" if visibility else tuple(NPM)] = outcome
    path = _prepared(tmp_path, project, (NPM, None), (MAKE, None))
    result = _start(tmp_path, path)
    assert result.exit_code == 2, result.output
    assert expected in result.output
    if "Zeitgrenze" in expected:
        assert "exit=" not in result.output
    assert ("agent",) not in log
    assert tuple(MAKE) not in log.commands()
    assert not store(tmp_path).record_path.exists()


def test_long_output_is_shortened_with_visible_marker(tmp_path):
    output = "A" * 3000 + "ENDE"

    def process(argv, **kwargs):
        assert kwargs == {"stdin": "", "cwd": tmp_path, "timeout_s": 5}
        return _failed(TurnStatus.NONZERO_EXIT, 1, output)

    with pytest.raises(PrepareError) as caught:
        prepare_run(RunStore(tmp_path, "r1"), process,
                    [{"argv": ["x" * 300], "timeout_s": 5}], tmp_path)
    message = str(caught.value)
    assert "Zeichen ausgelassen" in message
    assert "…(+" in message.splitlines()[0]
    assert message.endswith("ENDE")
    assert len(message) < 1500


def test_same_run_id_starts_after_failed_prepare(
    tmp_path, project, log,
):
    path = _prepared(tmp_path, project, (NPM, None))
    log.outcome[tuple(NPM)] = _failed(TurnStatus.NONZERO_EXIT, 1)
    assert _start(tmp_path, path).exit_code == 2
    del log.outcome[tuple(NPM)]
    assert start(tmp_path, path)["status"] == "stopped"
    assert log.commands()[:2] == [tuple(NPM), tuple(NPM)]


def test_existing_run_rejected_before_prepare(tmp_path, project, log):
    path = _prepared(tmp_path, project, (NPM, None))
    assert start(tmp_path, path)["status"] == "stopped"
    before = len(log)
    result = _start(tmp_path, path)
    assert result.exit_code == 2, result.output
    assert "Lauf r7 existiert bereits unter" in result.output
    assert len(log) == before


def test_existing_record_message_equals_package_runner(tmp_path):
    runs = RunStore(tmp_path, "r1")
    runs.run_dir.mkdir()
    runs.save_record({})

    def forbidden(*args, **kwargs):
        raise AssertionError("kein Prozessaufruf erwartet")

    with pytest.raises(RunStoreError) as caught:
        prepare_run(runs, forbidden, [{"argv": NPM, "timeout_s": 1}],
                    tmp_path)
    assert str(caught.value) == (
        f"Lauf r1 existiert bereits unter {tmp_path}; status und "
        "resume zeigen und setzen ihn fort, eine andere Lauf-ID "
        "beginnt neu"
    )


def test_resume_does_not_prepare_again(tmp_path, project, log):
    path = _prepared(tmp_path, project, (NPM, None))
    assert start(tmp_path, path)["status"] == "stopped"
    path.write_text(path.read_text().replace(
        "max_agent_calls = 1", "max_agent_calls = 6"
    ))
    result = invoke(tmp_path, "resume", "r7", "--profile", str(path))
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == "finished"
    assert log.commands().count(tuple(NPM)) == 1


def test_resume_profile_with_other_prepare_is_another_run(
    tmp_path, project, log,
):
    path = _prepared(tmp_path, project, (NPM, None))
    assert start(tmp_path, path)["status"] == "stopped"
    before = store(tmp_path).record_path.read_bytes()
    path.write_text(path.read_text().replace('"ci"', '"install"'))
    result = invoke(tmp_path, "resume", "r7", "--profile", str(path))
    assert result.exit_code == 2, result.output
    assert "prepare: anderer Lauf" in result.output
    assert store(tmp_path).record_path.read_bytes() == before


def test_legacy_snapshot_without_prepare_resumes(
    tmp_path, project, log,
):
    path = _profile(tmp_path, project, "x:1")
    assert start(tmp_path, path)["status"] == "stopped"
    record = store(tmp_path).load_record()
    del record["data"]["profile"]["prepare"]
    store(tmp_path).save_record(record)
    result = invoke(tmp_path, "resume", "r7")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == "stopped"


@pytest.mark.parametrize(("entry", "field"), [
    ("[]", "argv"), ('["x"]\ntimeout_s = inf', "timeout_s"),
    ('["x"]\ntimeout_s = 0', "timeout_s"),
    (f'["x"]\ntimeout_s = {10**400}', "timeout_s"),
    ('["x"]\nname = "x"', "name"),
])
def test_invalid_prepare_entry_names_its_path(tmp_path, entry, field):
    text = f"{BASE}[container]\n[[prepare]]\nargv = {entry}\n"
    with pytest.raises(ProfileError, match=rf"^prepare\.0\.{field}: "):
        load_test_profile(tmp_path, text)
