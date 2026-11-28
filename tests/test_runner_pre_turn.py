"""Gegenfälle des Nachweises „kein Turn begonnen“ mit echtem Ledger."""

import json
from pathlib import Path

import pytest

from ki_dev.adapter.executors.contract import TurnResult, TurnStatus
from ki_dev.run_store import RunStore
from ki_dev.runner.call_ledger import CallLedger
from ki_dev.runner.pre_turn import answer_required, retry_blocker
from tests.test_runner_cli_package import invoke
from tests.test_runner_cli_package import project as project_fixture
from tests.test_runner_cli_retry import halted

ASK = "Lauf wartet auf eine Antwort: --answer"
_DROP = object()
STALE = "ki-dev -f implement resume r7 --answer ANTWORT_JSON"


@pytest.fixture
def project(tmp_path, monkeypatch):
    return project_fixture.__wrapped__(tmp_path, monkeypatch)


def _files(tmp_path):
    store = RunStore(tmp_path / "runs", "r7")
    pending = store.load_record()["pending"]
    calls = store.run_dir / "calls"
    return store, pending, (
        calls / f"{pending['call_id']}-start.json",
        calls / f"{pending['call_id']}-result.json",
    )


def _edit(path, **changes):
    document = json.loads(path.read_text())
    for key, value in changes.items():
        if value is _DROP:
            del document[key]
        else:
            document[key] = value
    path.write_text(json.dumps(document))


@pytest.mark.parametrize(("which", "changes", "reason"), [
    ("result", {"started": _DROP}, "Feld started ungültig"),
    ("result", {"started": True}, "Feld started ungültig"),
    ("result", {"started": "false"}, "Feld started ungültig"),
    ("result", {"started": 0}, "Feld started ungültig"),
    ("result", {"usage": {"cost_usd": 0.5}}, "Feld usage ungültig"),
    ("start", {"metered": False}, "Feld metered ungültig"),
    ("start", {"metered": "geheim"}, "Feld metered ungültig"),
    ("start", {"operation": 17}, "Feld operation ungültig"),
    ("start", {"operation": _DROP}, "Feld operation ungültig"),
    ("start", {"operation": "op-99999999"}, "fremde Operation"),
])
def test_invalid_evidence_keeps_halt(
    tmp_path, project, monkeypatch, which, changes, reason,
):
    process, _ = halted(tmp_path, project, monkeypatch, probe_ok=False)
    store, _, (start, result) = _files(tmp_path)
    _edit(start if which == "start" else result, **changes)
    status = json.loads(invoke(tmp_path, "status", "r7").stdout)

    resumed = invoke(tmp_path, "resume", "r7")

    assert resumed.exit_code == 2
    assert ASK in resumed.output and reason in resumed.output
    assert "geheim" not in resumed.output
    assert process.calls == ["probe"]
    assert status["next"].endswith("--answer ANTWORT_JSON")


@pytest.mark.parametrize(("which", "reason"), [
    (0, "Startdatei calls/"), (1, "Ergebnisdatei calls/"),
])
def test_missing_evidence_names_file(
    tmp_path, project, monkeypatch, which, reason,
):
    process, _ = halted(tmp_path, project, monkeypatch, probe_ok=False)
    _files(tmp_path)[2][which].unlink()

    resumed = invoke(tmp_path, "resume", "r7")

    assert resumed.exit_code == 2
    assert reason in resumed.output and "fehlt" in resumed.output
    assert process.calls == ["probe"]


def test_usage_record_blocks_retry(tmp_path, project, monkeypatch):
    process, _ = halted(tmp_path, project, monkeypatch, probe_ok=False)
    store, pending, _ = _files(tmp_path)
    usage = store.run_dir / "usage" / pending["call_id"]
    usage.mkdir(parents=True)
    (usage / "000001.json").write_text("{}")

    resumed = invoke(tmp_path, "resume", "r7")

    assert resumed.exit_code == 2
    assert "Verbrauchsbeleg" in resumed.output
    assert process.calls == ["probe"]


def test_other_os_error_is_reported_without_retry(
    tmp_path, project, monkeypatch,
):
    process, _ = halted(tmp_path, project, monkeypatch, probe_ok=False)
    store, _, (_, result) = _files(tmp_path)
    record = store.record_path.read_bytes()
    read = Path.read_text

    def denied(path, *args, **kwargs):
        if path == result:
            raise PermissionError("kein Zugriff")
        return read(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", denied)
    resumed = invoke(tmp_path, "resume", "r7")

    assert resumed.exit_code != 0
    assert "kein Zugriff" in resumed.output
    assert process.calls == ["probe"]
    assert store.record_path.read_bytes() == record


def test_stale_note_is_overridden_by_status_without_writing(
    tmp_path, project, monkeypatch,
):
    halted(tmp_path, project, monkeypatch, probe_ok=False)
    store = RunStore(tmp_path / "runs", "r7")
    (note,) = (store.run_dir / "handoffs").glob("*-start_failed.json")
    _edit(note, next=STALE)
    before = {p: p.read_bytes() for p in store.run_dir.rglob("*")
              if p.is_file()}

    status = json.loads(invoke(tmp_path, "status", "r7").stdout)

    assert status["next"] == "ki-dev -f implement resume r7"
    assert "commands" not in status
    assert {p: p.read_bytes() for p in store.run_dir.rglob("*")
            if p.is_file()} == before


def _paused(tmp_path, event, result):
    """Datensatz-Fakten eines Halts nach ``event`` mit echtem Ledger."""
    store = RunStore(tmp_path, "p")
    ledger = CallLedger(store)
    ledger.reserve("op-00000003-a", "op-00000003", True, "claude-cli")
    if result is not None:
        ledger.finish("op-00000003-a", result, None)
    store.append_event({
        "line": 1, "region": "halt", "event": event,
        "target": "paused_interactive",
    })
    return store, {
        "status": "paused_interactive", "line": 1,
        "pending": {"id": "op-00000003", "call_id": "op-00000003-a"},
    }


def _result(status, **kwargs):
    return TurnResult(status, None, "", "", (), 0.0, **kwargs)


def test_legacy_start_error_evidence_allows_retry(tmp_path):
    store, record = _paused(tmp_path, "agent_failed", None)
    (store.run_dir / "calls" / "op-00000003-a-result.json").write_text(
        json.dumps({"status": "start_error", "started": False,
                    "duration_s": 0.0, "usage": None, "error": "x"})
    )
    assert answer_required(store, record) is None


def test_started_failed_turn_requires_answer(tmp_path):
    store, record = _paused(
        tmp_path, "agent_failed", _result(TurnStatus.NONZERO_EXIT),
    )
    message = answer_required(store, record)
    assert message.startswith(ASK) and "Feld started" in message


@pytest.mark.parametrize("change", [
    {"event": "escalation"}, {"status": "waiting"}, {"call_id": None},
])
def test_other_halts_keep_plain_answer_request(tmp_path, change):
    store, record = _paused(
        tmp_path, change.get("event", "agent_failed"),
        _result(TurnStatus.START_ERROR),
    )
    record["status"] = change.get("status", record["status"])
    if "call_id" in change:
        record["pending"]["call_id"] = None
    assert answer_required(store, record) == ASK
    assert retry_blocker(store, **record) is not None
