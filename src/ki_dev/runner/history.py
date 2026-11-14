"""Status und Verlauf aus gespeicherten Daten, ohne Executor."""

from ki_dev.flow.binding import validate
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner.events import ABLAUF
from ki_dev.runner.history_format import (
    _REVIEW_HALTS,
    _answer,
    _findings,
    _line,
    _wrapped,
)
from ki_dev.runner.package_store import _RECORD
from ki_dev.runner.safety import CallLedger


def status_document(store: RunStore) -> dict:
    """Datensatz, Halt-Notiz, Manifest und Verbrauch nur lesen."""
    record = store.load_record()
    if not isinstance(record, dict):
        raise RunStoreError(f"Lauf {store.run_id}: Datensatz fehlt")
    validate(record, {
        **_RECORD,
        "required": [*_RECORD["required"], "status", "state"],
    }, "record")
    status, state = record["status"], record["state"]
    reason = record.get("halt_reason")
    artifacts = store.artifact_ids()
    if reason is None and status == "finished" and artifacts:
        last = store.load_artifact(artifacts[-1]) or {}
        reason = last.get("failed", {}).get("detail")
    note = store.run_dir / "handoffs" / (
        f"rev{record['revision']:06d}-{status}.json"
    )
    if reason is None and note.exists():
        reason = store._load_json(note).get("reason")
    return {
        "run_id": store.run_id, "status": status, "state": state,
        "reason": reason, "usage": CallLedger(store).totals(),
        "profile": store.load_manifest().get("profile"),
    }


def run_history(store: RunStore) -> list[str]:
    """Genommene Ablaufkanten samt Tests und Review aus Artefakten."""
    status = status_document(store)
    lines = []
    round_id = 1
    operation = None
    for row in store.load_events():
        if row["region"] == "operation" and row["event"] == "hold":
            operation = f"op-{row['line']:08d}"
        if row["region"] != ABLAUF:
            continue
        artifact = store.load_artifact(operation) if operation else {}
        result = (artifact or {}).get("result", {})
        if not isinstance(result, dict):
            result = {}
        update = result.get("update", {})
        label = f"Runde {round_id}"
        verdict = update.get("verdict")
        report = result.get("report")
        if verdict:
            if verdict["event"] in _REVIEW_HALTS:
                lines += _wrapped(label, "Review", _answer(verdict))
            else:
                lines.append(_line(label, "Review", _answer(verdict)))
            lines += _findings(label, {**verdict, **update})
        elif report:
            for check in report.get("commands", []):
                passed = check.get("exit_code") == 0
                outcome = "bestanden" if passed else "fehlgeschlagen"
                lines.append(_line(
                    label, "Tests", f"{check['name']} {outcome}"
                ))
        else:
            lines.append(_line(
                label, row.get("actor") or "", str(row["event"])
            ))
        if "count_round" in row["actions"]:
            round_id += 1
    if status["status"] == "finished":
        data = store.load_record()["data"]
        integration = data.get("integration") or {}
        lines.append(_line(
            "Abschluss", "", integration.get("detail")
            or status["state"],
        ))
    else:
        lines.append(_line(
            "Halt", "", status["reason"] or status["status"]
        ))
    return [
        f"Lauf {store.run_id}: {status['status']} nach "
        f"{round_id} {'Runde' if round_id == 1 else 'Runden'}",
        *lines,
    ]
