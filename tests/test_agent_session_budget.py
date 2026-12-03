"""Budget als Voraussetzung einer Agentensitzung im Runner."""

import json

import pytest

from ki_dev.adapter.agent import AgentSession
from ki_dev.adapter.contract import TurnPrompt
from ki_dev.adapter.executors import ClaudeCliAdapter, Effort
from ki_dev.adapter.executors.contract import (
    TurnBudget,
    TurnResult,
    TurnStatus,
)
from ki_dev.run_store import RunStore
from ki_dev.runner.limits import CALL_DEFAULTS
from ki_dev.runner.profile import ProfileError, executors, load_profile
from tests.executor_specs import LOCAL
from tests.test_runner_profile import BASE


def _profile(tmp_path, fields="", transport="claude", role=None):
    text = BASE.replace(
        'executor = "mock"\n'
        'answers = [\'{"event":"done","attempt":"{attempt}"}\']',
        f'executor = "{transport}"\nmodel = "model"\neffort = "low"'
        + (fields if role in (None, "worker") else ""),
    ).replace(
        'executor = "codex"\nmodel = "model-name"\neffort = "high"',
        f'executor = "{transport}"\nmodel = "model"\neffort = "high"'
        + (fields if role in (None, "review") else ""),
    )
    path = tmp_path / "budget.toml"
    path.write_text(text)
    return load_profile(path)


def test_session_requires_budget_at_construction():
    args = (object(), None, "model", Effort.LOW)
    with pytest.raises(TypeError, match="budget"):
        AgentSession(*args, spec=LOCAL)
    for invalid in (None, {}, 1):
        with pytest.raises(TypeError, match="budget"):
            AgentSession(*args, budget=invalid, spec=LOCAL)


@pytest.mark.parametrize("transport", ["claude", "codex"])
@pytest.mark.parametrize("custom", [False, True])
def test_runner_passes_profile_budget_to_each_role(
    tmp_path, transport, custom
):
    fields = "\nmax_turns = 27\nmax_budget_usd = 4.5" if custom else ""
    profile = _profile(tmp_path, fields, transport)
    actors = executors(
        profile, RunStore(tmp_path, "budgets"), process=None
    )
    for role in ("worker", "review"):
        actor = actors[role]
        assert isinstance(actor, AgentSession)
        own = profile.limits["role"][role]
        assert actor.budget == TurnBudget(
            **{name: own[name] for name in CALL_DEFAULTS}
        )
        assert own["max_turns"] == (
            27 if custom else CALL_DEFAULTS["max_turns"]
        )
        assert own["max_budget_usd"] == (
            4.5 if custom else CALL_DEFAULTS["max_budget_usd"]
        )
        requests = []

        def send(request, requests=requests):
            requests.append(request)
            return TurnResult(
                TurnStatus.OK,
                0,
                "ok",
                "",
                (),
                0,
                session_id="budgeted",
            )

        actor.executor.send_turn = send
        assert (
            actor.ask(TurnPrompt("attempt", "prompt", tmp_path)) == "ok"
        )
        assert requests[0].budget == actor.budget


def test_real_claude_session_sends_role_limits_and_collects_usage(
    tmp_path,
):
    profile = _profile(
        tmp_path, "\nmax_turns = 27\nmax_budget_usd = 4.5"
    )
    calls = []

    def process(argv, **_kwargs):
        calls.append(argv)
        if argv[1:] == ["--version"]:
            output = f"{ClaudeCliAdapter.cli_version_pin} (Claude Code)"
        else:
            output = json.dumps(
                {
                    "type": "result",
                    "subtype": "success",
                    "is_error": False,
                    "result": "ok",
                    "session_id": "budgeted",
                    "num_turns": 1,
                    "total_cost_usd": 0.1,
                    "usage": {
                        "input_tokens": 10,
                        "output_tokens": 2,
                        "cache_read_input_tokens": 0,
                        "cache_creation_input_tokens": 0,
                    },
                }
            )
        return TurnResult(TurnStatus.OK, 0, output, "", argv, 0)

    actors = executors(
        profile, RunStore(tmp_path, "cli"), process=process
    )
    for actor in actors.values():
        assert isinstance(actor.executor, ClaudeCliAdapter)
        actor.executor.quota_dir = tmp_path / "quota"
        assert (
            actor.ask(TurnPrompt("attempt", "prompt", tmp_path)) == "ok"
        )
        argv = calls[-1]
        assert argv[argv.index("--max-turns") + 1] == "27"
        assert argv[argv.index("--max-budget-usd") + 1] == "4.5"
        assert argv[argv.index("--output-format") + 1] == "stream-json"
        assert actor.last_result.usage_event.tokens.fresh_input == 10
    assert len(calls) == 4


@pytest.mark.parametrize("role", ["worker", "review"])
@pytest.mark.parametrize(
    ("name", "value"),
    [
        (name, value)
        for name in ("max_turns", "max_budget_usd")
        for value in ("0", "-1", '"secret"', "true", "nan", "inf")
    ]
    + [
        (name, value)
        for name in ("max_turns", "max_context_tokens")
        for value in ("1.0", "1.5")
    ],
)
def test_invalid_role_budget_is_rejected_before_executor(
    tmp_path, monkeypatch, role, name, value
):
    def forbidden(*_args, **_kwargs):
        pytest.fail("Kein Agentenaufruf bei ungültigem Profil")

    monkeypatch.setattr(
        "ki_dev.runner.profile.build_executor", forbidden
    )
    with pytest.raises(
        ProfileError, match=rf"^{role}\.{name}:"
    ) as error:
        profile = _profile(tmp_path, f"\n{name} = {value}", role=role)
        executors(
            profile, RunStore(tmp_path, "invalid"), process=forbidden
        )
    assert "secret" not in str(error.value)
