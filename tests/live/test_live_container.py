"""Container und Schutzhalte mit echter CLI, nur explizit am Host.

Der Verwalter führt diese Tests mit KI_DEV_LIVE=1 aus. Fehlendes
Docker wird vor Projektaufbau und Agentenaufrufen übersprungen.
"""

import json
import shutil
import subprocess
import sys

import pytest

from tests.live.feature_support import FeatureRun
from tests.live.support import container_workspace

pytestmark = [pytest.mark.live, pytest.mark.docker]


@pytest.fixture
def tmp_path():
    """Nur Container-Fälle brauchen einen freigegebenen Testordner."""
    with container_workspace() as directory:
        yield directory


@pytest.fixture(params=["codex"], ids=["codex-terra"])
def executor(request):
    return request.param


def require_docker(env):
    """Verbrauchsfreie Prüfung von CLI und Daemon, ohne Image-Bau."""
    if not shutil.which("docker", path=env["PATH"]):
        pytest.skip("Docker fehlt: CLI nicht im PATH")
    try:
        result = subprocess.run(
            ["docker", "info"], env=env, capture_output=True,
            text=True, timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        pytest.skip(f"Docker nicht erreichbar: {exc}")
    if result.returncode != 0:
        pytest.skip("Docker-Daemon nicht erreichbar: " + result.stderr)


@pytest.fixture(autouse=True)
def docker_available(live_env):
    require_docker(live_env)


@pytest.fixture
def container_profile(live_profile):
    # Im Container gilt dessen PATH, nicht sys.executable des Hosts.
    probe = (
        "import os; "
        "assert os.environ.get('KI_DEV_AGENT_CONTAINER') == '1'; "
        "print('Live-Vorlauf im Agent-Container')"
    )
    source = live_profile.read_text().replace(
        "max_agent_calls = 6", "max_agent_calls = 3"
    ).replace(
        f'argv = [{json.dumps(sys.executable)}, "-c", "print(1)"]',
        'argv = ["python", "-c", ' + json.dumps(probe) + ']',
    )
    live_profile.write_text(source + '\n[container]\n')
    return live_profile


@pytest.fixture
def container_run(tmp_path, live_paths, live_env, container_profile,
                  live_project):
    return FeatureRun(
        tmp_path, live_paths, live_env, container_profile, live_project
    )


def stopped_with_note(run, status):
    assert status["status"] == "stopped", status
    # Status nochmals über die echte CLI lesen, nicht nur Startdaten.
    current = run.cli("status", run.store.run_id)
    assert current == status
    notes = [json.loads(path.read_text()) for path in (
        run.store.run_dir / "handoffs"
    ).glob("*.json")]
    assert any(note["status"] == status["status"]
               and note["reason"] == status["reason"]
               and note["state"] == status["state"]
               and "resume" in note["next"] for note in notes), notes


def test_container_finished(container_run):
    """[container]: echter Executor und [[tests]] bis Integration."""
    run = container_run
    status = run.start()
    run.finished(status)
    assert status["usage"]["calls"] >= 2, status
    assert status["usage"]["tokens"] > 0, status
    report = run.store.load_record()["data"]["report"]
    check, = report["commands"]
    assert check["status"] == "pass", check
    assert "Live-Vorlauf im Agent-Container" in check["detail"], check
    assert (run.paths.target / "HALLO.md").read_bytes() == b"Hallo\n"


def test_worker_timeout_resume_answer(container_run):
    """Zeitgrenze: Prozessfehler-Halt, Notiz und echte Fortsetzung."""
    run = container_run
    run.profile.write_text(run.profile.read_text().replace(
        '[worker]\n', '[worker]\ntimeout_s = 1\n'
    ).replace('[limits]\n', '[limits]\nprocess_retries = 1\n'))
    status = run.start()
    stopped_with_note(run, status)
    assert status["usage"]["calls"] == 1, status
    assert any(e["event"] == "process_error"
               for e in run.store.load_events())
    result, = (run.store.run_dir / "calls").glob("*-result.json")
    assert json.loads(result.read_text())["status"] == "timeout"
    run.profile.write_text(run.profile.read_text().replace(
        "timeout_s = 1\n", "timeout_s = 360\n"
    ))
    answer = "Zeitgrenze erhöht; HALLO.md wie beauftragt fertigstellen."
    run.finished(run.resume(
        "--profile", str(run.profile), "--answer", answer,
    ))
    record = run.store.load_record()
    assert record["data"]["resumptions"][-1]["answer"] == answer
    assert (run.paths.target / "HALLO.md").read_bytes() == b"Hallo\n"


def test_quota_reserve_before_call(container_run):
    """Kontingentreserve: echte Messung, Halt vor Aufrufbuchung."""
    run = container_run
    run.profile.write_text(run.profile.read_text().replace(
        "min_remaining_percent = 25", "min_remaining_percent = 99"
    ))
    status = run.start()
    stopped_with_note(run, status)
    assert "Kontingentreserve unterschritten" in status["reason"]
    assert status["usage"]["calls"] == 0, status
    assert not list((run.store.run_dir / "calls").glob("*-start.json"))
    assert not any(e["event"] == "process_error"
                   for e in run.store.load_events())
