"""Offline-Vertrag der Live-Tests: Opt-in, Profile, Anmeldung."""

import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from ki_dev.runner.profile import load_profile
from tests.live import support

EFFORT = support.EFFORT
MODELS = support.MODELS
ROOT = support.ROOT
executor = support.executor
live_env = support.live_env
live_paths = support.live_paths
live_profile = support.live_profile
require_login = support.require_login


@pytest.mark.parametrize("opt_in", [None, "0", "true"])
def test_live_collection_skips_without_explicit_opt_in(opt_in):
    env = dict(os.environ)
    env.pop("KI_DEV_LIVE", None)
    if opt_in is not None:
        env["KI_DEV_LIVE"] = opt_in
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-m", "live", "tests/live",
         "-v", "-rs"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    for name in ("codex-terra", "claude-haiku"):
        assert f"test_live_run[{name}] SKIPPED" in result.stdout
        for test in (
            "correction_reuses_session", "correction_handoff",
            "decision_resume_answer",
            "resume_preflight_skip", "worker_handoff", "review_handoff",
            "measurements", "review_protocol_first_attempt",
            "review_read_only", "agent_call_limit",
        ):
            assert (f"test_{test}[{name}] SKIPPED"
                    in result.stdout)
    for test in ("container_finished", "worker_timeout_resume_answer",
                 "quota_reserve_before_call"):
        assert f"test_{test}[codex-terra] SKIPPED" in result.stdout
        assert f"test_{test}[claude-haiku]" not in result.stdout
    assert "test_host_turn_without_subagent_tools SKIPPED" in (
        result.stdout
    )
    assert (
        "test_next_state_reads_the_cache_of_the_session SKIPPED"
        in result.stdout
    )
    assert (
        "test_claude_session_stays_on_host_and_resumes SKIPPED"
        in result.stdout
    )
    assert "28 skipped" in result.stdout
    assert "warning" not in result.stdout.lower()
    assert "echte Agenten brauchen KI_DEV_LIVE=1" in result.stdout


def test_live_profile_is_valid(live_profile, live_paths, executor):
    profile = load_profile(live_profile)
    assert profile.workdir == live_paths.work
    assert profile.access_profile == "write"
    assert profile.finalization["target_workdir"] == str(
        live_paths.target
    )
    assert profile.finalization["target_ref"] == "refs/heads/main"
    for role in ("worker", "review"):
        assert profile.roles[role]["executor"] == executor
        assert profile.roles[role]["model"] == MODELS[executor]
        assert profile.roles[role]["effort"] == EFFORT
    assert profile.limits["run"]["max_agent_calls"] == 6
    assert profile.limits["run"]["max_claude_cost_usd"] == 0.5
    assert profile.limits["run"]["min_remaining_percent"] == 25
    assert len(profile.tests) == 1


def test_live_environment_uses_shared_cleanup(monkeypatch, live_env):
    monkeypatch.setenv("KI_DEV_FLOW_PATH", "/wrong/flow")
    for name in ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID",
                 "CLAUDE_EFFORT", "CLAUDE_PID"):
        monkeypatch.setenv(name, "outer-session")
    # Hilfe direkt aufrufen: Fixture oben entstand vor monkeypatch.
    result = subprocess.run(
        ["bash", str(ROOT / "scripts/live-env.sh"), "/test/venv/bin",
         sys.executable, "-c",
         "import os; print('\\n'.join(os.environ))"],
        capture_output=True, text=True, check=True,
    )
    names = result.stdout.splitlines()
    assert "KI_DEV_FLOW_PATH" not in names
    assert "CLAUDECODE" not in names
    assert not any(name.startswith("CLAUDE_CODE_") for name in names)
    assert "CLAUDE_EFFORT" not in names
    assert "CLAUDE_PID" not in names
    assert live_env["PYTHONPATH"] == str(ROOT / "src")


def test_missing_cli_skips_with_reason(monkeypatch, executor):
    monkeypatch.setattr("shutil.which", lambda *_args, **_kwargs: None)
    with pytest.raises(pytest.skip.Exception, match="CLI fehlt"):
        require_login(executor, {"PATH": "/missing"})


@pytest.mark.parametrize("code", [0, 1])
def test_missing_login_skips_with_reason(monkeypatch, executor, code):
    monkeypatch.setattr(
        "shutil.which", lambda *_args, **_kwargs: "/cli"
    )
    monkeypatch.setattr(
        subprocess, "run", lambda *_args, **_kwargs: SimpleNamespace(
            returncode=code, stdout='{"loggedIn": false}'
        ),
    )
    if executor == "codex" and code == 0:
        require_login(executor, {"PATH": "/cli"})
    else:
        with pytest.raises(
            pytest.skip.Exception, match="Anmeldung fehlt"
        ):
            require_login(executor, {"PATH": "/cli"})


def test_auth_command_errors_are_not_missing_login(
    monkeypatch, executor
):
    monkeypatch.setattr(
        "shutil.which", lambda *_args, **_kwargs: "/cli"
    )
    monkeypatch.setattr(
        subprocess, "run", lambda *_args, **_kwargs: SimpleNamespace(
            returncode=2
        ),
    )
    with pytest.raises(AssertionError, match="nicht prüfbar"):
        require_login(executor, {"PATH": "/cli"})


@pytest.mark.parametrize("configured", [False, True])
def test_container_workspace_location_and_cleanup(
    tmp_path, monkeypatch, configured
):
    monkeypatch.setattr(support, "ROOT", tmp_path)
    if configured:
        root = tmp_path / "shared"
        monkeypatch.setenv("KI_DEV_LIVE_TMP", str(root))
    else:
        monkeypatch.delenv("KI_DEV_LIVE_TMP", raising=False)
        root = tmp_path / ".local/var/live-tmp"
    with support.container_workspace() as first:
        assert first.parent == root
        assert first.is_dir()
        with support.container_workspace() as second:
            assert second.parent == root
            assert second != first
        assert not second.exists()
    assert not first.exists()


def test_container_workspace_cleanup_on_error(tmp_path, monkeypatch):
    monkeypatch.setenv("KI_DEV_LIVE_TMP", str(tmp_path))
    with pytest.raises(RuntimeError, match="Abbruch"), \
            support.container_workspace() as directory:
        raise RuntimeError("Abbruch")
    assert not directory.exists()


@pytest.mark.parametrize(
    "mode", ["api-key", "apikey"], ids=["datei-fehlt", "modus-falsch"]
)
def test_unusable_claude_key_choice_fails(tmp_path, monkeypatch, mode):
    """Eine unbrauchbare Schlüsselwahl schlägt fehl, statt zu
    überspringen; die Abo-Anmeldung wird nicht gefragt."""
    monkeypatch.setattr(support, "require_login", _no_login)
    env = {"KI_DEV_CLAUDE_AUTH": mode, "XDG_CONFIG_HOME": str(tmp_path)}
    failed = pytest.raises(
        pytest.fail.Exception, match="KI_DEV_CLAUDE_AUTH"
    )
    with failed:
        support.require_claude_access(env)


def test_claude_key_choice_skips_login_check(tmp_path, monkeypatch):
    monkeypatch.setattr(support, "require_login", _no_login)
    key = tmp_path / "ki-dev/anthropic-api-key"
    key.parent.mkdir()
    key.write_text("sk-test\n", encoding="utf-8")
    key.chmod(0o600)
    support.require_claude_access(
        {"KI_DEV_CLAUDE_AUTH": "api-key",
         "XDG_CONFIG_HOME": str(tmp_path)}
    )


def test_claude_subscription_checks_login(monkeypatch):
    calls = []
    monkeypatch.setattr(
        support, "require_login",
        lambda executor, env: calls.append((executor, env)),
    )
    env = {"PATH": "/cli"}
    support.require_claude_access(env)
    assert calls == [("claude", env)]


def _no_login(_executor, _env):
    raise AssertionError("Abo-Anmeldung darf nicht gefragt werden")
