"""``ki-dev runs`` bei beschädigten oder alten Aufrufnachweisen: echte
Läufe, deren Nachweise danach gezielt verändert werden."""

import errno
import json
import sys

import pytest

from ki_dev.adapter.executors.contract import TurnResult, TurnStatus
from ki_dev.run_store import RunStore
from ki_dev.runner.call_ledger import CallLedger
from ki_dev.runner.call_proof import unstarted_blocker
from ki_dev.runner.call_records import load_result, load_start
from ki_dev.runner.pre_turn import retry_blocker
from ki_dev.usage import CounterScope, UsageEvent, UsageStatus
from ki_dev.usage_accounting import is_finite_number, project_event
from tests.test_call_order import (
    SESSION,
    attribution,
    call,
    ledger_for,
    legacy_call,
)
from tests.test_runner_cli_retry import halted
from tests.test_runner_overview import (
    _build,
    _cli,
    _document,
    _finished,
    _rewrite,
)
from tests.test_runner_pre_turn import _files

CALL = "op-00000090-aaaa"
OTHER = "op-00000090-bbbb"
START = f"calls/{CALL}-start.json"
RESULT = f"calls/{CALL}-result.json"
NOT_UTF8 = b"\xff\n"


def test_records_of_the_ledger_pass_the_contract(tmp_path):
    ledger = ledger_for(tmp_path)
    ledger.reserve(
        CALL, "op-00000090", True, "claude-cli",
        attribution=attribution(SESSION), group="gruppe",
    )
    usage = {
        "input_tokens": 1, "output_tokens": 1,
        "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0,
        "cost_usd": 0.5,
    }
    ledger.finish(CALL, TurnResult(
        TurnStatus.OK, 0, "ok", "", (), 1.0, usage=usage,
    ), None)
    ledger.reserve(OTHER, "op-00000090", True, "claude-cli")
    ledger.abandon(OTHER, 2.0)
    for call_id in (CALL, OTHER):
        assert load_start(ledger.store, call_id)["metered"] is True
    assert load_result(ledger.store, CALL)["session_cost_usd"] == 0.5
    assert load_result(ledger.store, OTHER)["upper_bound"] == {
        "cost_usd": 2.0,
    }


def _damaged_run(tmp_path, monkeypatch, damage) -> RunStore:
    """Zwei beendete Läufe; der zweite erhält einen weiteren Aufruf
    und wird danach beschädigt."""
    _build(tmp_path, monkeypatch, "repo-a", _finished)
    store = _build(tmp_path, monkeypatch, "repo-b", _finished)
    call(CallLedger(store), CALL, 0.5)
    damage(store)
    return store


def _broken_message(tmp_path):
    """Meldung des einzigen unlesbaren Laufs neben dem lesbaren."""
    document = _document(tmp_path, exit_code=1)
    assert [row["repo"] for row in document["runs"]] == ["repo-a"]
    broken, = document["unreadable"]
    assert (broken["repo"], broken["run_id"]) == ("repo-b", "r7")
    return broken["message"]


def _change(name, change):
    return lambda store: _rewrite(store.run_dir / name, change)


def _replace(name, content: bytes):
    return lambda store: (store.run_dir / name).write_bytes(content)


def _bind(**fields):
    return _change(START, lambda v: v["attribution"].update(fields))


def _usage_without_event(store):
    path, = (store.run_dir / "usage" / CALL).glob("*.json")
    _rewrite(path, lambda v: v.pop("event"))


@pytest.mark.parametrize(("damage", "expected"), [
    (
        _change(START, lambda v: v.pop("metered")),
        f"{START}: metered (required)",
    ),
    (_replace(START, b"[]"), f"{START}: $ (type)"),
    (_replace(RESULT, b"[]"), f"{RESULT}: $ (type)"),
    (_bind(purpose="geheim"), f"{START}: attribution.purpose (enum)"),
    (_bind(role=None), f"{START}: attribution.role (type)"),
    (
        _bind(geheim="x"),
        f"{START}: attribution.geheim (additionalProperties)",
    ),
    (
        _change(START, lambda v: v.update(seq=0)),
        f"{START}: seq (minimum)",
    ),
    (
        _change(RESULT, lambda v: v.update(session_cost_usd="geheim")),
        f"{RESULT}: session_cost_usd (type)",
    ),
    (
        _change(RESULT, lambda v: v.update(upper_bound={})),
        f"{RESULT}: upper_bound.cost_usd (required)",
    ),
    (
        _change(
            RESULT, lambda v: v.update(session_cost_usd=float("nan")),
        ),
        f"{RESULT}: session_cost_usd (finite)",
    ),
    (
        _change(RESULT, lambda v: v.update(session_cost_usd=10**400)),
        f"{RESULT}: session_cost_usd (finite)",
    ),
    (
        _change(RESULT, lambda v: v.update(
            upper_bound={"cost_usd": float("inf")},
        )),
        f"{RESULT}: upper_bound.cost_usd (finite)",
    ),
    (
        _change(START, lambda v: v.update(group="g", operation=[])),
        f"{START}: operation (type)",
    ),
    (
        _change(START, lambda v: (
            v.update(group="g"), v.pop("operation"),
        )),
        f"{START}: operation (required)",
    ),
    (_usage_without_event, f"usage/{CALL}/"),
    (_replace(START, NOT_UTF8), f"{CALL}-start.json"),
    (_replace(RESULT, NOT_UTF8), f"{CALL}-result.json"),
])
def test_damaged_evidence_is_unreadable(
    tmp_path, monkeypatch, damage, expected,
):
    _damaged_run(tmp_path, monkeypatch, damage)
    message = _broken_message(tmp_path)
    assert expected in message
    assert SESSION not in message
    assert "geheim" not in message.replace("attribution.geheim", "")


def test_events_with_invalid_encoding(tmp_path, monkeypatch):
    _damaged_run(
        tmp_path, monkeypatch, _replace("events.jsonl", NOT_UTF8),
    )
    assert _broken_message(tmp_path) == (
        "ungültige Kodierung: events.jsonl"
    )


def test_start_failed_run_with_invalid_encoding(tmp_path, monkeypatch):
    def failed(base, project, patch):
        halted(base, project, patch, probe_ok=False)

    _build(tmp_path, monkeypatch, "repo-a", _finished)
    store = _build(tmp_path, monkeypatch, "repo-b", failed)
    record = store.load_record()
    assert record["status"] == "start_failed"
    name = f"calls/{record['pending']['call_id']}-start.json"
    (store.run_dir / name).write_bytes(NOT_UTF8)
    assert name in _broken_message(tmp_path)


def test_legacy_order_message_names_no_session(tmp_path, monkeypatch):
    def two_continuing(store):
        ledger = CallLedger(store)
        legacy_call(ledger, "op-00000001-aaaa", 1.0, SESSION)
        legacy_call(ledger, "op-00000001-bbbb", 2.0, SESSION)

    _damaged_run(tmp_path, monkeypatch, two_continuing)
    assert _broken_message(tmp_path) == (
        "Reihenfolge der Aufrufe op-00000001 unbestimmt (Altdaten)"
    )
    assert SESSION not in _cli(tmp_path).output


@pytest.mark.parametrize(("named", "expected"), [
    (False, "Laufdaten nicht lesbar"),
    (True, "nicht lesbar: record.json"),
])
def test_os_error_while_reading(tmp_path, monkeypatch, named, expected):
    store = _damaged_run(tmp_path, monkeypatch, lambda _store: None)
    load = RunStore.load_record

    def failing(self):
        if self.run_dir != store.run_dir:
            return load(self)
        filename = (str(self.record_path),) if named else ()
        raise OSError(errno.EACCES, "kein Zugriff", *filename)

    monkeypatch.setattr(RunStore, "load_record", failing)
    assert _broken_message(tmp_path) == expected


def test_invalid_usage_content_stays_a_gap(tmp_path, monkeypatch):
    _damaged_run(
        tmp_path, monkeypatch,
        _change(RESULT, lambda v: v.update(usage="geheim")),
    )
    document = _document(tmp_path)
    rows = {row["repo"]: row for row in document["runs"]}
    assert rows["repo-b"]["cost_complete"] is False
    assert document["unreadable"] == []


def test_cost_beyond_float_stays_a_gap(tmp_path, monkeypatch):
    _damaged_run(
        tmp_path, monkeypatch,
        _change(RESULT, lambda v: v["usage"].update(cost_usd=10**400)),
    )
    document = _document(tmp_path)
    rows = {row["repo"]: row for row in document["runs"]}
    assert rows["repo-b"]["cost_complete"] is False
    assert document["unreadable"] == []


def _break_json(store, name):
    """``name`` im Laufordner mit ungültigem JSON schreiben."""
    path = store.run_dir / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"{")


@pytest.mark.parametrize("name", [START, f"usage/{CALL}/000001.json"])
def test_invalid_json_names_file_without_run_dir(
    tmp_path, monkeypatch, name,
):
    store = _damaged_run(
        tmp_path, monkeypatch, lambda s: _break_json(s, name),
    )
    message = _broken_message(tmp_path)
    assert name in message
    assert str(store.run_dir) not in message


def test_start_failed_run_with_invalid_usage_json(
    tmp_path, monkeypatch,
):
    def failed(base, project, patch):
        halted(base, project, patch, probe_ok=False)
        store, pending, _ = _files(base)
        name = f"usage/{pending['call_id']}/000001.json"
        _break_json(store, name)

    _build(tmp_path, monkeypatch, "repo-a", _finished)
    store = _build(tmp_path, monkeypatch, "repo-b", failed)
    record = store.load_record()
    assert record["status"] == "start_failed"
    call_id = record["pending"]["call_id"]
    reason = f"Verbrauchsbeleg usage/{call_id} vorhanden"
    assert retry_blocker(
        store, status=record["status"], pending=record["pending"],
        line=record["line"],
    ) == reason
    assert unstarted_blocker(
        store, call_id, record["pending"]["id"],
    ) == reason
    message = _broken_message(tmp_path)
    assert f"usage/{call_id}/000001.json" in message
    assert str(store.run_dir) not in message


def test_usage_files_match_loaded_usage(tmp_path):
    ledger = ledger_for(tmp_path)
    ledger.reserve(CALL, "op-00000090", True, "claude-cli")
    for source in ("eins", "zwei", "drei"):
        ledger.record_usage(CALL, UsageEvent(
            UsageStatus.UNAVAILABLE, "claude", source,
            CounterScope.CALL_TOTAL, session_id=SESSION,
        ), source, summary=True)
    ledger.reconcile(CALL, {"usage": {
        "input_tokens": 1, "output_tokens": 1,
        "cache_read_input_tokens": 0,
        "cache_creation_input_tokens": 0, "cost_usd": 0.5,
    }})
    files = ledger.store.usage_files(CALL)
    assert len(files) == 3
    assert files == sorted(files)
    assert [json.loads(path.read_text()) for path in files] == (
        ledger.store.load_usage(CALL)
    )


@pytest.mark.parametrize("value", [0, sys.float_info.max])
def test_finite_number_accepts_limits(value):
    assert is_finite_number(value) is True


@pytest.mark.parametrize("value", [
    float("nan"), float("inf"), float("-inf"), 10**400, -(10**400),
    True, "1",
])
def test_finite_number_rejects(value):
    assert is_finite_number(value) is False


def test_event_time_beyond_float_is_invalid():
    event = UsageEvent(
        UsageStatus.UNAVAILABLE, "claude", "quelle",
        CounterScope.CALL_TOTAL, event_time=10**400,
    )
    with pytest.raises(ValueError, match="invalid usage timestamp"):
        project_event(event)


def test_start_without_seq_stays_readable(tmp_path, monkeypatch):
    store = _damaged_run(
        tmp_path, monkeypatch, _change(START, lambda v: v.pop("seq")),
    )
    assert "seq" not in json.loads((store.run_dir / START).read_text())
    document = _document(tmp_path)
    assert {row["repo"] for row in document["runs"]} == {
        "repo-a", "repo-b",
    }
    assert document["unreadable"] == []


@pytest.mark.parametrize(("suffix", "kind"), [
    ("start", "Startdatei"), ("result", "Ergebnisdatei"),
])
@pytest.mark.parametrize(("content", "problem"), [
    (b"{", ": kein gültiges JSON"),
    (NOT_UTF8, ": ungültige Kodierung"),
    (b"[]", ": Feld $ ungültig"),
    (None, " fehlt"),
])
def test_proof_names_unreadable_record_relative_to_run(
    tmp_path, suffix, kind, content, problem,
):
    ledger = ledger_for(tmp_path)
    ledger.reserve(CALL, "op-00000090", True)
    ledger.finish(CALL, TurnResult(
        TurnStatus.START_ERROR, None, "", "", (), 0.0,
    ), None)
    assert unstarted_blocker(ledger.store, CALL, "op-00000090") is None
    name = f"calls/{CALL}-{suffix}.json"
    if content is None:
        (ledger.store.run_dir / name).unlink()
    else:
        (ledger.store.run_dir / name).write_bytes(content)
    assert unstarted_blocker(ledger.store, CALL, "op-00000090") == (
        f"{kind} {name}{problem}"
    )


def test_proof_names_start_condition_before_missing_result(tmp_path):
    ledger = ledger_for(tmp_path)
    ledger.reserve(CALL, "op-00000090", False)
    assert unstarted_blocker(ledger.store, CALL, "op-00000090") == (
        f"Startdatei {START}: Feld metered ungültig"
    )


def test_proof_names_result_condition_before_foreign_operation(
    tmp_path,
):
    ledger = ledger_for(tmp_path)
    ledger.reserve(CALL, "op-00000090", True)
    ledger.finish(CALL, None, None)
    assert unstarted_blocker(ledger.store, CALL, "op-00000099") == (
        f"Ergebnisdatei {RESULT}: Feld started ungültig"
    )


def test_metadata_with_final_newline_stays_valid(tmp_path, monkeypatch):
    """Semantik der Metadatenregel: ``$`` lässt einen abschließenden
    Zeilenumbruch zu, beim Schreiben wie beim Lesen."""
    def with_newline(store):
        _bind(role="worker\n")(store)
        path, = (store.run_dir / "usage" / CALL).glob("*.json")
        _rewrite(path, lambda v: v["event"].update(source="quelle\n"))

    _damaged_run(tmp_path, monkeypatch, with_newline)
    assert _document(tmp_path)["unreadable"] == []
