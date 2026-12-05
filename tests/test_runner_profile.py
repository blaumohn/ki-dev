"""Profile des neuen Ausführers: Daten, Diagnose und Rollentransport."""

import hashlib
import io
from dataclasses import replace

import pytest

from ki_dev.adapter import manual, mock
from ki_dev.adapter.agent import AgentSession
from ki_dev.adapter.contract import AnswerPending, TurnPrompt
from ki_dev.adapter.executors import (
    ExecutorSpec,
    TurnResult,
    TurnStatus,
)
from ki_dev.flow.model import load_flow
from ki_dev.flow.review_flow import ReviewFlow
from ki_dev.flow_ops.review.answers import ReviewOps
from ki_dev.run_store import RunStore
from ki_dev.runner.limits import ROLE_DEFAULTS, resolve
from ki_dev.runner.profile import (
    DEFAULT_CHECK_TIMEOUT_S,
    ProfileError,
    executors,
    limits,
    load_profile,
)
from tests import test_runner_cli_resume as resume_tests

BASE = '''\
workdir = "/tmp/project"
access_profile = "write"
[worker]
executor = "mock"
answers = ['{"event":"done","attempt":"{attempt}"}']
[review]
executor = "codex"
model = "model-name"
effort = "high"
[finalization]
target_workdir = "/tmp/target"
target_ref = "main"
commit_message = "Implement task"
'''


def profile(tmp_path, text=BASE):
    path = tmp_path / "profile.toml"
    path.write_text(text, encoding="utf-8")
    return load_profile(path)


def test_load_roles_limits_and_file_digest(tmp_path):
    text = BASE + '''\
[limits]
max_agent_calls = 4
[flow_limits]
changes_rounds = 2
[container]
launcher = "/tmp/launcher"
[[tests]]
name = "unit"
argv = ["pytest", "tests/test_unit.py"]
timeout_s = 30
[recheck]
argv = ["python3", "-"]
timeout_s = 15
stdin_file = "../cases.py"
'''
    loaded = profile(tmp_path, text)
    assert loaded.path == tmp_path / "profile.toml"
    assert loaded.sha256 == hashlib.sha256(text.encode()).hexdigest()
    assert str(loaded.workdir) == "/tmp/project"
    assert loaded.access_profile == "write"
    assert loaded.roles["worker"]["executor"] == "mock"
    assert loaded.roles["review"]["executor"] == "codex"
    assert loaded.limits == {
        "run": {"max_agent_calls": 4},
        "role": dict.fromkeys(("worker", "review"), ROLE_DEFAULTS),
        "flow": {"changes_rounds": 2},
    }
    assert loaded.container == {"launcher": "/tmp/launcher"}
    assert loaded.tests[0]["argv"] == ["pytest", "tests/test_unit.py"]
    assert loaded.recheck == {
        "argv": ["python3", "-"],
        "timeout_s": 15,
        "stdin_file": "../cases.py",
    }
    assert "recheck" not in loaded.roles
    assert loaded.finalization["target_ref"] == "main"


def test_limits_resolve_with_implement_package(tmp_path):
    loaded = profile(tmp_path, BASE + '''\
[flow_limits]
changes_rounds = 2
worker_attempts = 7
max_failed_corrections = 1
max_stagnant_changes = 4
''')
    ops = ReviewOps(ReviewFlow(load_flow("implement")))
    resolved = resolve(
        limits(loaded), loaded.roles,
        ops.flow_limits, ops.flow_limits_schema, phases=1,
    )
    assert resolved["run"]["max_agent_calls"] == 6
    assert resolved["role"] == loaded.limits["role"]
    assert resolved["flow"] == loaded.limits["flow"]
    given = limits(loaded)
    given["run"]["max_agent_calls"] = 999
    assert loaded.limits["run"] == {}


def test_recheck_without_optional_fields_uses_check_timeout(tmp_path):
    loaded = profile(tmp_path, BASE + '[recheck]\nargv = ["python3"]\n')
    assert loaded.recheck == {"argv": ["python3"], "timeout_s": 360.0}


def test_omitted_flow_limits_use_package_defaults(tmp_path):
    loaded = profile(tmp_path)
    ops = ReviewOps(ReviewFlow(load_flow("implement")))
    resolved = resolve(
        limits(loaded), loaded.roles,
        ops.flow_limits, ops.flow_limits_schema, phases=1,
    )
    assert resolved["flow"] == ops.flow_limits
    assert loaded.container is None
    assert loaded.tests == []
    assert loaded.recheck is None
    assert loaded.usage_task is None


@pytest.mark.parametrize(
    ("text", "path", "secret"),
    [
        (BASE + "[safety_limits]\n", "safety_limits", None),
        (
            BASE.replace('executor = "mock"',
                         'executor = "private-executor"'),
            "worker.executor", "private-executor",
        ),
        (BASE + '[limits]\nmax_agent_calls = "4"\n',
         "limits.max_agent_calls", '"4"'),
        (BASE + '[limits]\nmax_claude_cost_usd = nan\n',
         "limits.max_claude_cost_usd", "nan"),
        (BASE.replace('model = "model-name"', 'timeout_s = nan\n'
                      'model = "model-name"'),
         "review.timeout_s", "nan"),
        (BASE.replace('effort = "high"', 'effort = "secret-effort"'),
         "review.effort", "secret-effort"),
        (BASE + '[limits]\nmax_fresh_tokens = true\n',
         "limits.max_fresh_tokens", "true"),
        (BASE + '[limits]\nunknown = "secret-value"\n',
         "limits.unknown", "secret-value"),
        (BASE.replace('effort = "high"', 'timeout_s = -12345'),
         "review.effort", "-12345"),
        (BASE.replace('effort = "high"', 'effort = "high"\n'
                      'budget = {timeout_s = 12}'),
         "review.budget", "12"),
        (BASE.replace('effort = "high"', 'effort = "high"\n'
                      'max_context_tokens = 0'),
         "review.max_context_tokens", None),
        (BASE + '[flow_limits]\nchanges_rounds = "secret-count"\n',
         "flow_limits.changes_rounds", "secret-count"),
        (BASE + '[recheck]\nargv = ["python3"]\nextra = "secret"\n',
         "recheck.extra", "secret"),
        (BASE + "[recheck]\nargv = []\n", "recheck.argv", None),
        (BASE + '[container]\nimage = ""\n', "container.image", None),
        (BASE + '[container]\nimage = 7\n', "container.image", "7"),
        (BASE + '[[tests]]\nname = "unit"\nargv = ["true"]\n'
         'base_check = "secret-flag"\n',
         "tests.0.base_check", "secret-flag"),
    ],
)
def test_invalid_profile_reports_path_without_value(
    tmp_path, text, path, secret
):
    with pytest.raises(ProfileError) as error:
        profile(tmp_path, text)
    assert str(error.value).startswith(f"{path}:")
    if secret:
        assert secret not in str(error.value)


def test_invalid_toml_does_not_expose_input(tmp_path):
    with pytest.raises(ProfileError, match=r"^\$: TOML$"):
        profile(tmp_path, 'secret-input = "unterminated')


def test_process_and_role_budget_share_configuration(tmp_path):
    loaded = profile(tmp_path, BASE.replace(
        'effort = "high"', '''\
 effort = "high"
 timeout_s = 321
 max_context_tokens = 12345
 max_usage_delta_percentage_points = 9
'''))
    store = RunStore(tmp_path / "runs", "test")
    calls = []

    def process(*args, **kwargs):
        calls.append((args, kwargs))
        return TurnResult(
            status=TurnStatus.OK, stdout="answer", session_id="new-id",
            exit_code=0, stderr="", argv=[], duration_s=0,
        )

    actors = executors(loaded, store, process=process)
    assert isinstance(actors["worker"], mock.MockAnswers)
    actor = actors["review"]
    assert isinstance(actor, AgentSession)
    assert actor.executor._runner is process
    assert actor.budget.timeout_s == actor.executor.timeout_s == 321
    assert actor.budget.max_context_tokens == 12345
    assert actor.budget.max_usage_delta_percentage_points == 9
    assert loaded.limits["role"]["review"][
        "max_context_tokens"
    ] == actor.budget.max_context_tokens
    # Die vollständige CLI-Auswertung ist durch Adaptertests gedeckt;
    # hier prüfen wir Übergabe und Sitzungsnachweis ohne Anbieterzugang.
    requests = []

    def send(request):
        requests.append(request)
        return process()

    actor.executor.send_turn = send
    prompt = TurnPrompt("attempt-1", "prompt", tmp_path)
    assert actor.ask(prompt) == "answer"
    assert requests[0].budget == actor.budget
    assert store.load_session("review", "codex") == "new-id"
    again = executors(loaded, store, process=process)["review"]
    assert again.session_id == "new-id"
    explicit = replace(loaded, roles={
        "review": {**loaded.roles["review"], "session_id": "explicit"}
    })
    actor = executors(explicit, store, process=None)["review"]
    assert actor.session_id == "explicit"
    assert actor.on_session is None
    assert actors["worker"].ask(prompt) == (
        '{"event":"done","attempt":"attempt-1"}'
    )
    with pytest.raises(RuntimeError, match="keine Antwort"):
        actors["worker"].ask(prompt)


@pytest.mark.parametrize("name", ["manual", "inbox"])
def test_manual_transports(tmp_path, monkeypatch, capsys, name):
    loaded = profile(tmp_path, BASE.replace(
        '[worker]\nexecutor = "mock"\n'
        'answers = [\'{"event":"done","attempt":"{attempt}"}\']',
        f'[writer]\nexecutor = "{name}"',
    ))
    store = RunStore(tmp_path / "runs", "test")
    actor = executors(loaded, store, process=None)["writer"]
    assert isinstance(actor, manual.ManualRelay)
    assert actor.role == "writer"
    prompt = TurnPrompt("attempt-1", "prompt", tmp_path)
    if name == "inbox":
        with pytest.raises(AnswerPending):
            actor.ask(prompt)
        path, = actor.transport.directory.glob("*.input.md")
        assert path.read_text() == "prompt"
        path.with_name(path.name.replace(".input.", ".answer.")
                       ).write_text("answer")
    else:
        class Input:
            buffer = io.BytesIO(b"answer")

        monkeypatch.setattr("sys.stdin", Input())
    assert actor.ask(prompt) == "answer"
    if name == "manual":
        assert capsys.readouterr().out == "prompt\n"


def test_schema_uses_executor_declarations(tmp_path, monkeypatch):
    from ki_dev.adapter.registry import executor_specs

    declared = dict(executor_specs())
    declared["custom"] = ExecutorSpec(
        "custom", "codex-cli", frozenset()
    )
    monkeypatch.setattr(
        "ki_dev.runner.profile.executor_specs", lambda: declared
    )
    loaded = profile(tmp_path, BASE.replace('"codex"', '"custom"'))
    actor = executors(
        loaded, RunStore(tmp_path, "custom"), process=None
    )["review"]
    assert actor.spec.name == "custom"
    assert actor.spec.transport == "codex-cli"


@pytest.mark.parametrize("parent", [False, True])
def test_complete_usage_task_with_optional_parent(tmp_path, parent):
    binding = {
        "bead_id": "x-1", "task_revision": "v1",
        "family_id": "x", "family_revision": "v1",
    }
    if parent:
        binding["parent_bead_id"] = "x"
    text = BASE + "[usage_task]\n" + "".join(
        f'{key} = "{value}"\n' for key, value in binding.items()
    )
    assert profile(tmp_path, text).usage_task == binding


@pytest.mark.parametrize(("table", "field"), [
    ('[[tests]]\nname = "unit"\nargv = ["true"]\n',
     "tests.0.timeout_s"),
    ('[recheck]\nargv = ["true"]\n', "recheck.timeout_s"),
])
def test_overflowing_command_timeout_is_profile_error(
    tmp_path, table, field
):
    with pytest.raises(ProfileError, match=field.replace(".", r"\.")):
        profile(tmp_path, BASE + table + f"timeout_s = {10**400}\n")


@pytest.fixture
def resume_project(tmp_path, monkeypatch):
    return resume_tests.project_fixture.__wrapped__(
        tmp_path, monkeypatch
    )


@pytest.mark.parametrize("field", ["tests", "recheck"])
def test_resume_rejects_overflowing_stored_timeout(
    tmp_path, resume_project, monkeypatch, field,
):
    calls = resume_tests.writing_mock(monkeypatch, metered=True)
    path = resume_tests.profile(tmp_path, resume_project, bound=1)
    assert resume_tests.start(tmp_path, path)["status"] == "stopped"
    record = resume_tests.store(tmp_path).load_record()
    command = {"argv": ["true"], "timeout_s": 10**400}
    if field == "tests":
        record["data"]["profile"][field] = [{"name": "unit", **command}]
        expected = "tests.0.timeout_s"
    else:
        record["data"]["profile"][field] = command
        expected = "recheck.timeout_s"
    resume_tests.store(tmp_path).save_record(record)
    before = resume_tests.store(tmp_path).record_path.read_bytes()
    result = resume_tests.invoke(tmp_path, "resume", "r7")
    assert result.exit_code == 2, result.output
    assert expected in result.output
    assert len(calls) == 1
    assert (resume_tests.store(tmp_path).record_path.read_bytes()
            == before)


def test_test_stage_final_loads(tmp_path):
    loaded = profile(tmp_path, BASE + (
        '[[tests]]\nname = "unit"\nargv = ["true"]\n'
        '[[tests]]\nname = "suite"\nargv = ["true"]\nstage = "final"\n'
    ))
    assert [item.get("stage") for item in loaded.tests] == [
        None, "final",
    ]


def test_unknown_test_stage_is_profile_error(tmp_path):
    with pytest.raises(ProfileError, match=r"^tests\.0\.stage: enum$"):
        profile(tmp_path, BASE + (
            '[[tests]]\nname = "unit"\nargv = ["true"]\n'
            'stage = "nightly"\n'
        ))


def test_profile_stages_equal_preflight_stages():
    """Das Profilschema darf ops nicht importieren; die Stufen bleiben
    dennoch dieselben wie ``Stage`` des Vorlaufs."""
    from ki_dev.ops.checks.preflight_config import STAGES
    from ki_dev.runner.profile import profile_schema

    check = profile_schema()["properties"]["tests"]["items"]
    assert check["properties"]["stage"]["enum"] == list(STAGES)


PREPARE = '[[prepare]]\nargv = ["npm", "ci"]\n'


def test_prepare_keeps_order_and_default_timeout(tmp_path):
    loaded = profile(tmp_path, BASE + "[container]\n" + PREPARE
                     + '[[prepare]]\nargv = ["make"]\ntimeout_s = 9\n')
    assert loaded.prepare == [
        {"argv": ["npm", "ci"], "timeout_s": DEFAULT_CHECK_TIMEOUT_S},
        {"argv": ["make"], "timeout_s": 9},
    ]


@pytest.mark.parametrize("access", ["write", "host"])
def test_prepare_without_container_is_rejected(tmp_path, access):
    text = BASE.replace('"write"', f'"{access}"') + PREPARE
    with pytest.raises(ProfileError, match=r"^container: prepare verl"):
        profile(tmp_path, text)
