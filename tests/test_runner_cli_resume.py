"""Fortsetzung im Paket-Pfad: Grenzen, Antworten und Beads-Drift."""

import hashlib
import json
from dataclasses import replace
from types import SimpleNamespace

import pytest

from ki_dev.adapter.executors import Measure
from ki_dev.adapter.executors.quota_contract import (
    QuotaMeasurement,
    QuotaStatus,
)
from ki_dev.adapter.mock import MockAnswers
from ki_dev.deltas import ChangeMedium, DeltaCommandError, VcsRef
from ki_dev.flow.model import load_flow
from ki_dev.run_store import RunStore
from ki_dev.runner import beads_base, cli
from ki_dev.runner.quota_baseline import QuotaBaseline
from tests.executor_specs import BOOKED
from tests.test_runner_cli_package import (  # noqa: F401
    invoke,
    profile,
    writing_mock,
)
from tests.test_runner_cli_package import project as project_fixture


@pytest.fixture
def project(tmp_path, monkeypatch):
    return project_fixture.__wrapped__(tmp_path, monkeypatch)


def start(tmp_path, path):
    result = invoke(tmp_path, "start", "x-1", "--profile", str(path),
                    "--run-id", "r7")
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout)


def store(tmp_path):
    return RunStore(tmp_path / "runs", "r7")


def continued(tmp_path, *args):
    result = invoke(tmp_path, "resume", "r7", *args)
    assert result.exit_code == 0, result.output
    return result, json.loads(result.stdout)


@pytest.mark.parametrize("limit,initial", [
    ("max_agent_calls", 1), ("max_fresh_tokens", 30),
])
def test_limits_refresh_and_survive_without_profile(
    tmp_path, project, monkeypatch, limit, initial,
):
    calls = writing_mock(monkeypatch, metered=True)
    path = profile(tmp_path, project, bound=1)
    if limit != "max_agent_calls":
        path.write_text(path.read_text().replace(
            "max_agent_calls = 1", f"{limit} = {initial}"
        ))
    assert start(tmp_path, path)["status"] == "stopped"
    manifest = store(tmp_path).manifest_path.read_bytes()
    path.write_text(path.read_text().replace(
        f"{limit} = {initial}", f"{limit} = 1000"
    ) + '\n[flow_limits]\nworker_attempts=20\n')
    _, document = continued(tmp_path)
    assert document["status"] == "stopped"
    assert len(calls) == 1
    result, document = continued(tmp_path, "--profile", str(path))
    assert document["status"] == "finished"
    assert len(calls) == 2
    assert f"{limit} {initial} → 1000" in result.stderr
    record = store(tmp_path).load_record()
    assert record["limits"]["flow"]["worker_attempts"] == 20
    assert record["data"]["profile"]["sha256"] == hashlib.sha256(
        path.read_bytes()
    ).hexdigest()
    assert store(tmp_path).manifest_path.read_bytes() == manifest
    messages = store(tmp_path).load_messages()
    assert any(f"{initial} → 1000" in change
               for row in messages for change in row["changes"])


def test_timeout_refresh_reaches_executor_and_is_persisted(
    tmp_path, project, monkeypatch,
):
    writing_mock(monkeypatch)
    original = cli.executors
    observed = []

    def factory(config, *args, **kwargs):
        agents = original(config, *args, **kwargs)
        ask = agents["worker"].ask

        def timed(request):
            timeout = config.roles["worker"]["timeout_s"]
            observed.append(timeout)
            if timeout < 3600:
                raise OSError("timeout_s=1200")
            return ask(request)

        agents["worker"].ask = timed
        return agents

    monkeypatch.setattr(cli, "executors", factory)
    path = profile(tmp_path, project, bound=10)
    path.write_text(path.read_text().replace(
        '[worker]\n', '[worker]\ntimeout_s=1200\n'
    ))
    assert start(tmp_path, path)["status"] == "stopped"
    path.write_text(path.read_text().replace(
        "timeout_s=1200", "timeout_s=3600"
    ).replace('[review]\n', '[review]\nmax_context_tokens=90000\n'))
    assert continued(tmp_path)[1]["status"] == "stopped"
    assert set(observed) == {1200}
    result, document = continued(
        tmp_path, "--profile", str(path),
        "--answer", "Zwischenstand im Arbeitsbaum",
    )
    assert document["status"] == "finished"
    assert store(tmp_path).load_record()["data"]["feedback"] is None
    assert observed[-1] == 3600
    assert "worker.timeout_s 1200 → 3600" in result.stderr
    assert "max_context_tokens 80000 → 90000" in result.stderr
    path.unlink()
    # Ein beendeter Lauf bleibt auch ohne Profil-Datei lesbar.
    assert continued(tmp_path)[1]["status"] == "finished"


@pytest.mark.parametrize("field", ["workdir", "executor", "model"])
def test_identity_change_rejected_without_agent_or_record_change(
    tmp_path, project, monkeypatch, field,
):
    calls = writing_mock(monkeypatch, metered=True)
    path = profile(tmp_path, project, bound=1)
    if field == "model":
        path.write_text(path.read_text().replace(
            '[worker]\nexecutor = "mock"',
            '[worker]\nexecutor="codex"\nmodel="old"\neffort="low"',
        ).replace("answers = ['{}', '{}']\n", ""))
        original = cli.executors

        def factory(config, *args, **kwargs):
            agents = original(config, *args, **kwargs)
            agents["worker"] = MockAnswers(BOOKED, ["{}"])
            return agents

        monkeypatch.setattr(cli, "executors", factory)
        # Messwerte liefert dieses Doppel über die vorhandene Hilfe.
        writing_mock(monkeypatch, metered=True)
    assert start(tmp_path, path)["status"] == "stopped"
    before = store(tmp_path).record_path.read_bytes()
    count = len(calls)
    source = path.read_text()
    if field == "workdir":
        source = source.replace(
            str(project), str(tmp_path / "other"), 1
        )
    elif field == "executor":
        source = source.replace('executor = "mock"',
                                'executor = "inbox"', 1)
        source = source.replace("answers = ['{}', '{}']\n", "")
    else:
        source = source.replace('model="old"', 'model="new"')
    path.write_text(source)
    result = invoke(tmp_path, "resume", "r7", "--profile", str(path))
    assert result.exit_code == 2, result.output
    assert field in result.output
    assert "anderer Lauf" in result.output
    assert len(calls) == count
    assert store(tmp_path).record_path.read_bytes() == before


def test_review_delta_budget_keeps_baseline_across_resume(
    tmp_path, project, monkeypatch,
):
    calls = writing_mock(monkeypatch, metered=True)
    original = cli.executors

    def factory(config, run_store, **kwargs):
        agents = original(config, run_store, **kwargs)
        for role, agent in agents.items():
            agent.spec = replace(BOOKED, measures=frozenset({
                Measure.BUDGET, Measure.QUOTA,
            }))
            agent.measure_quota = lambda: QuotaMeasurement(
                QuotaStatus.MEASURED,
                used_percent=10 + 25 * len(calls), resets_at=9999999999,
            )
            QuotaBaseline(run_store).delta_percent(role, 10, 9999999999)
        return agents

    monkeypatch.setattr(cli, "executors", factory)
    path = profile(tmp_path, project)
    assert start(tmp_path, path)["state"] == "implement.review"
    baseline = (store(tmp_path).run_dir / "quota/review.json")
    before = baseline.read_bytes()
    assert continued(tmp_path)[1]["status"] == "stopped"
    path.write_text(path.read_text().replace(
        '[review]\n',
        '[review]\nmax_usage_delta_percentage_points=60\n',
    ))
    result, document = continued(tmp_path, "--profile", str(path))
    assert document["status"] == "finished"
    assert len(calls) == 2
    assert ("max_usage_delta_percentage_points 20.0 → 60"
            in result.stderr)
    assert baseline.read_bytes() == before


def test_beads_drift_requires_exact_ref_and_adopts_all_boundaries(
    tmp_path, project, monkeypatch,
):
    calls = writing_mock(monkeypatch, metered=True)
    path = profile(tmp_path, project, bound=1)
    start(tmp_path, path)
    record = store(tmp_path).load_record()
    for name in ("run_base", "round_base", "reviewed_refs"):
        record["data"][name] = {
            "git": {"medium": "git", "value": "head"},
            "beads": {"medium": "beads", "value": "old"},
        }
    store(tmp_path).save_record(record)
    new = VcsRef(ChangeMedium.BEADS, "new")
    monkeypatch.setattr(beads_base, "capture_beads_ref", lambda _: new)
    monkeypatch.setattr(beads_base, "build_beads_delta", lambda *_:
        SimpleNamespace(summary="Auftrag geändert", issues=(
            SimpleNamespace(issue_id="x-1"),
        )))
    path.write_text(path.read_text().replace(
        "max_agent_calls = 1", "max_agent_calls = 10"
    ))
    before = store(tmp_path).record_path.read_bytes()
    for options in ([], ["--accept-beads", "wrong"]):
        result = invoke(tmp_path, "resume", "r7", "--profile",
                        str(path), *options)
        assert result.exit_code == 2, result.output
        assert "--accept-beads new" in result.output
        assert len(calls) == 1
        assert store(tmp_path).record_path.read_bytes() == before
    # Weitere Wirkungen dürfen unabhängig neue Git-Grenzen erfassen.
    _, document = continued(tmp_path, "--profile", str(path),
                            "--accept-beads", "new")
    assert document["status"] == "finished"
    proof = store(tmp_path).run_dir / "handoff/beads-accepted-new.json"
    assert json.loads(proof.read_text())["base"] == "old"
    assert store(tmp_path).load_record()["data"]["run_base"][
        "beads"
    ]["value"] == "new"


@pytest.mark.parametrize("status", ["paused_interactive", "waiting"])
def test_human_answer_resumes_through_package_runner(
    tmp_path, project, monkeypatch, status,
):
    writing_mock(monkeypatch)
    verdict = {
        "event": "fix", "detail": "Test ergänzen",
        "requirement_ref": "AC1", "observations": [],
        "answers": dict.fromkeys(
            load_flow("implement").review_questions, "geprüft"
        ),
    }
    path = profile(tmp_path, project, review=[verdict])
    path.write_text(path.read_text() + (
        '\n[flow_limits]\nworker_attempts=1\n'
    ))
    assert start(tmp_path, path)["status"] == "paused_interactive"
    if status == "waiting":
        record = store(tmp_path).load_record()
        record["status"] = status
        record["machine"]["state"] = [
            status if state == "paused_interactive" else state
            for state in record["machine"]["state"]
        ]
        store(tmp_path).save_record(record)
    rejected = invoke(tmp_path, "resume", "r7")
    assert rejected.exit_code == 2
    answer = '{"event":"correct","decision_text":"Variante B"}'
    _, document = continued(tmp_path, "--answer", '{"event":"answer"}')
    assert document["status"] == "awaiting_input"
    _, document = continued(tmp_path, "--answer", answer)
    assert document["status"] == "paused_interactive"
    record = store(tmp_path).load_record()
    assert record["data"]["attempts"] == 2
    assert record["data"]["feedback"] is None
    assert record["data"]["resumptions"][-1]["answer"] == answer
    assert any(row["event"] == "answer"
               for row in store(tmp_path).load_events())


def test_awaiting_input_consumes_answer_without_agent(
    tmp_path, project, monkeypatch,
):
    writing_mock(monkeypatch)
    path = profile(tmp_path, project)
    path.write_text(path.read_text().replace(
        'executor = "mock"', 'executor = "inbox"', 1,
    ).replace("answers = ['{}', '{}']\n", ""))
    assert start(tmp_path, path)["status"] == "awaiting_input"
    (project / "result.txt").write_text("Zwischenstand\n")
    _, document = continued(tmp_path, "--answer", "{}")
    assert document["status"] == "finished"
    assert store(tmp_path).load_record()["data"]["resumptions"][0][
        "answer"
    ] == "{}"
    assert any(row["adapter"] == "manual"
               and row["state"] == "implement"
               for row in store(tmp_path).load_events())


def test_source_halt_rejects_resume_without_changing_run(
    tmp_path, project, monkeypatch,
):
    calls = writing_mock(monkeypatch)
    verdict = {"event": "source", "detail": "Quelle fehlt",
        "requirement_ref": None, "observations": [],
        "answers": dict.fromkeys(
            load_flow("implement").review_questions, "geprüft"
        )}
    document = start(
        tmp_path, profile(tmp_path, project, review=[verdict]))
    assert document["status"] == "awaiting_input"
    assert document["state"] == "source"
    root = store(tmp_path).run_dir
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    messages = []
    for options in (("--answer", "Freitext"), (),
                    ("--answer", '{"event":"fix"}'),
                    ("--answer", '{"event":"imported"}')):
        result = invoke(tmp_path, "resume", "r7", *options)
        assert result.exit_code == 2, result.output
        assert result.stdout == ""
        error = json.loads(result.stderr)
        assert set(error) == {"error"}
        assert isinstance(error["error"], str)
        assert all(word in error["error"] for word in
                   ("source", "imported", "neuen Lauf"))
        messages.append(error)
        assert len(calls) == 2
        assert before == {p: p.read_bytes() for p in root.rglob("*")
                          if p.is_file()}
    assert all(message == messages[0] for message in messages)


def test_refreshed_limits_remain_effective_on_next_resume(
    tmp_path, project, monkeypatch,
):
    calls = writing_mock(monkeypatch, metered=True)
    verdict = {
        "event": "fix", "detail": "Test ergänzen",
        "requirement_ref": "AC1", "observations": [],
        "answers": dict.fromkeys(
            load_flow("implement").review_questions, "geprüft"
        ),
    }
    path = profile(tmp_path, project, bound=1, review=[verdict])
    assert start(tmp_path, path)["status"] == "stopped"
    path.write_text(path.read_text().replace(
        "max_agent_calls = 1", "max_agent_calls = 2"
    ))
    _, document = continued(tmp_path, "--profile", str(path))
    assert document["status"] == "stopped"
    assert document["state"] == "implement.correction"
    assert len(calls) == 2
    path.unlink()
    _, document = continued(tmp_path)
    assert document["status"] == "stopped"
    assert len(calls) == 2
    assert store(tmp_path).load_record()["limits"]["run"][
        "max_agent_calls"
    ] == 2


def test_beads_measurement_error_prevents_resume(
    tmp_path, project, monkeypatch,
):
    calls = writing_mock(monkeypatch, metered=True)
    path = profile(tmp_path, project, bound=1)
    start(tmp_path, path)
    record = store(tmp_path).load_record()
    record["data"]["run_base"] = {
        "beads": {"medium": "beads", "value": "old"}
    }
    store(tmp_path).save_record(record)

    def unavailable(_):
        raise DeltaCommandError("Dolt nicht erreichbar")

    monkeypatch.setattr(beads_base, "capture_beads_ref", unavailable)
    result = invoke(tmp_path, "resume", "r7", "--accept-beads", "new")
    assert result.exit_code == 2
    assert "Beads-Stand nicht prüfbar" in result.output
    assert len(calls) == 1
    assert store(tmp_path).load_record() == record
