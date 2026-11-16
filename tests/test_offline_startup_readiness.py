"""Offline-Nachweis mit PackageRunner, Git-Vorlauf und CallLedger.

Skriptierte Executoren ersetzen die Agenten; Auftragsbindung,
Arbeitsverzeichnis, Korrekturen, Stillstand und Status laufen über
runner/cli. Das Review erhält Kriterien und Prüfbericht; den Diff
liest es im Arbeitsbaum statt als alte Evidence-Projektion im Prompt.
"""

import json

import pytest

from ki_dev.flow.model import load_flow
from ki_dev.run_store import RunStore
from ki_dev.runner import cli
from tests.test_runner_cli_package import (
    invoke,
    profile,
)
from tests.test_runner_cli_package import (
    project as project_fixture,
)
from tests.test_runner_dispatch_budget import Booked


@pytest.fixture
def project(tmp_path, monkeypatch):
    return project_fixture.__wrapped__(tmp_path, monkeypatch)


class Scripted(Booked):
    """Booked bucht Testverbrauch; Skripte bearbeiten den Turn."""

    def __init__(self, store, script):
        super().__init__(["done"] * len(script))
        self.store = store
        self.script = list(script)
        self.requests = []

    def ask(self, request):
        super().ask(request)
        self.requests.append(request)
        return self.script.pop(0)(request)


def _verdict(event, *, detail="", ref=None):
    return json.dumps({
        "event": event, "detail": detail, "requirement_ref": ref,
        "answers": dict.fromkeys(
            load_flow("implement").review_questions, "geprüft",
        ), "observations": [],
    })


def _start(tmp_path, project, monkeypatch, worker, review):
    store = RunStore(tmp_path / "runs", "offline")
    agents = {
        "worker": Scripted(store, worker),
        "review": Scripted(store, review),
    }
    monkeypatch.setattr(cli, "executors", lambda *_, **__: agents)
    path = profile(tmp_path, project, bound=20)
    path.write_text(path.read_text() + (
        '\n[flow_limits]\nchanges_rounds=5\n'
        'max_failed_corrections=10\nmax_stagnant_changes=2\n'
    ))
    result = invoke(tmp_path, "start", "x-1", "--profile", str(path),
                    "--run-id", "offline")
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout), store, agents


def _assert_status_only_reads(tmp_path, store, monkeypatch, expected):
    before = {p: p.read_bytes() for p in store.run_dir.rglob("*")
              if p.is_file()}

    def forbidden(*_, **__):
        pytest.fail("Status darf weder Profil noch Executor laden")

    monkeypatch.setattr(cli, "executors", forbidden)
    monkeypatch.setattr(cli, "load_profile", forbidden)
    result = invoke(tmp_path, "status", "offline")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == expected
    assert before == {p: p.read_bytes()
                      for p in store.run_dir.rglob("*") if p.is_file()}


def test_offline_run_connects_reader_contract_progress_workdir_report(
    tmp_path, project, monkeypatch,
):
    def write_typo(request):
        assert request.workdir == project
        (request.workdir / "greeting.txt").write_text("helo")
        return "{}"

    def fix_typo(request):
        assert request.workdir == project
        assert "Tippfehler" in request.prompt
        (request.workdir / "greeting.txt").write_text("hello\n")
        return "{}"

    def demand_fix(request):
        assert request.workdir == project
        assert (request.workdir / "greeting.txt").read_text() == "helo"
        assert "AC1" in request.prompt
        assert "profile-unit" in request.prompt
        return _verdict("fix", detail="Tippfehler", ref="AC1")

    def approve(request):
        text = (request.workdir / "greeting.txt").read_text()
        assert text == "hello\n"
        return _verdict("PASS")

    result, store, agents = _start(
        tmp_path, project, monkeypatch,
        [write_typo, fix_typo], [demand_fix, approve],
    )
    assert result["status"] == "finished"
    assert result["usage"]["calls"] == 4
    assert result["usage"]["tokens"] == 120
    assert (project / "greeting.txt").read_text() == "hello\n"
    assert len(agents["worker"].requests) == 2
    assert len(agents["review"].requests) == 2
    assert store.load_record()["data"]["verdict"]["event"] == "PASS"
    _assert_status_only_reads(tmp_path, store, monkeypatch, result)


def test_offline_run_pauses_on_stagnation_and_stays_readable(
    tmp_path, project, monkeypatch,
):
    def touch(request):
        (request.workdir / "greeting.txt").write_text(
            f"helo {len(request.prompt)}",
        )
        return "{}"

    def still_wrong(_request):
        return _verdict("fix", detail="weiterhin helo", ref="AC1")

    result, store, agents = _start(
        tmp_path, project, monkeypatch,
        [touch, touch], [still_wrong, still_wrong],
    )
    assert result["status"] == "paused_interactive"
    assert result["reason"] == "escalation.stagnation"
    assert result["usage"]["calls"] == 4
    assert len(agents["worker"].requests) == 2
    data = store.load_record()["data"]
    assert "Stillstand: AC1" in data["escalation_detail"]
    assert data["fix_refs"] == ["AC1", "AC1"]
    handoffs = list((store.run_dir / "handoffs").glob("*.json"))
    assert len(handoffs) == 1
    note = json.loads(handoffs[0].read_text())
    assert note["reason"] == "escalation.stagnation"
    before = (project / "greeting.txt").read_bytes()
    _assert_status_only_reads(tmp_path, store, monkeypatch, result)
    assert (project / "greeting.txt").read_bytes() == before
