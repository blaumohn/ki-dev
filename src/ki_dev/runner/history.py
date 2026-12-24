"""Status und Verlauf aus gespeicherten Daten, ohne Executor.

    Lauf version-fix: finished nach 3 Runden
      Runde 1  Review    decision: Test widerspricht dem Kriterium
      Runde 1  Mensch    correct; Bead geändert: Kriterien
      Runde 2  Review    fix (AC2): test_version.py anpassen
      Runde 3  Review    PASS
      Abschluss          Fast-forward integriert

Haltegründe werden auf höchstens drei Zeilen umbrochen; Antworten
des Menschen stehen nach dem Halt, dem ihre Fortsetzung folgt.
"""

from datetime import datetime

from ki_dev.flow.binding import validate
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner.call_ledger import CallLedger
from ki_dev.runner.events import ABLAUF
from ki_dev.runner.history_format import (
    _REVIEW_HALTS,
    _answer,
    _findings,
    _head,
    _human,
    _line,
    _wrapped,
)
from ki_dev.runner.pre_turn import retry_blocker
from ki_dev.runner.quota_wait import DRIVEN
from ki_dev.runner.record_contract import RECORD_SCHEMA
from ki_dev.runner.session_handoff import answer_commands, next_command


def status_document(store: RunStore) -> dict:
    """Datensatz, Halt-Notiz, Manifest und Verbrauch nur lesen."""
    writer_before = store.writer_active()
    record = store.load_record()
    if not isinstance(record, dict):
        raise RunStoreError(f"Lauf {store.run_id}: Datensatz fehlt")
    validate(record, {
        **RECORD_SCHEMA,
        "required": [*RECORD_SCHEMA["required"], "status", "state"],
    }, "record")
    status, state = record["status"], record["state"]
    reason = record.get("halt_reason")
    artifacts = store.artifact_ids()
    if reason is None and status == "finished" and artifacts:
        last = store.load_artifact(artifacts[-1]) or {}
        reason = last.get("failed", {}).get("detail")
    hints = {}
    if params := record["data"].get("profile", {}).get("params"):
        hints["params"] = params
    note = halt_note(store, record)
    if reason is None:
        reason = note.get("reason")
    schema = note.get("output_schema", {})
    event = schema.get("properties", {}).get("event", {})
    for name in ("next", "next_unchanged", "next_profile"):
        if name in note:
            hints[name] = note[name]
    if "enum" in event:
        hints["answers"] = event["enum"]
        if "next" in hints:
            hints["commands"] = answer_commands(hints["next"], schema)
    for name in (
        "answer_effects", "questions", "unanswered", "questions_error",
    ):
        if name in note:
            hints[name] = note[name]
    manifest = store.load_manifest()
    if status in {"paused_interactive", "start_failed"}:
        # Aus dem Datensatz, nicht aus der Notiz: auch Altläufe mit
        # veraltetem Hinweis nennen den zulässigen Befehl.
        retry = retry_blocker(
            store, status=status, pending=record.get("pending"),
            line=record["line"],
        ) is None
        hints["next"] = next_command(
            manifest["package"], store.run_id, status, retry=retry,
        )
        if retry:
            hints.pop("commands", None)
    # Die Abfrage vor dem Datensatz schließt einen gerade endenden
    # Lauf aus, die danach einen gerade beginnenden.
    if (
        status in DRIVEN and not writer_before
        and not store.writer_active()
    ):
        # Prozess endete ohne Halt (Strg-C, kill, Absturz): Der
        # Datensatz bleibt stehen, nur das Statusdokument leitet ab.
        status = "aborted"
        reason = (
            f"Prozess ohne Halt beendet; resume setzt am Zustand "
            f"{state} fort."
        )
        hints["next"] = next_command(
            manifest["package"], store.run_id, status
        )
    return {
        "run_id": store.run_id, "status": status, "state": state,
        "reason": reason,
        "usage": CallLedger(store).totals(include_groups=True),
        "profile": manifest.get("profile"),
        **hints,
    }


def halt_note(store: RunStore, record: dict) -> dict:
    """Notiz des Halts, in dem ``record`` steht; ``{}`` ohne Notiz."""
    note = store.run_dir / "handoffs" / (
        f"rev{record['revision']:06d}-{record['status']}.json"
    )
    return store._load_json(note) if note.exists() else {}


def run_history(store: RunStore) -> list[str]:
    """Genommene Ablaufkanten samt Tests und Review aus Artefakten."""
    status = status_document(store)
    lines = []
    round_id = 1
    operation = None
    flow_hold_line = None
    resumed_event = None
    record = store.load_record()
    data = record["data"]
    for kind, row in _timeline(store.load_events(), data):
        label = f"Runde {round_id}"
        if kind == "resume":
            text, resumed_event = _human(row)
            if text:
                lines.append(_line(label, "Mensch", text))
            continue
        if row["region"] == ABLAUF and row["event"] == "hold":
            flow_hold_line = row["line"]
            continue
        if row["region"] == "operation" and row["event"] == "hold":
            line = row["line"]
            # Die ID bezieht sich auf die erste Kante desselben hold.
            if flow_hold_line == line - 1:
                line = flow_hold_line
            operation = f"op-{line:08d}"
            flow_hold_line = None
        if row["region"] != ABLAUF:
            if (
                row["region"] == "operation"
                and row["event"] == "protocol_error"
                and "answer_path" in row
            ):
                reason = " ".join(row["reason"].split())
                lines.append(
                    _head(label, "")
                    + f"Protokollfehler: {reason}; {row['answer_path']}"
                )
            continue
        artifact = store.load_artifact(operation) if operation else {}
        result = (artifact or {}).get("result", {})
        if not isinstance(result, dict):
            result = {}
        if row["event"] == "frozen" and result.get("ignored_beads"):
            lines.append(_line(
                label, "Beads", "Fremde Vorgänge geändert: "
                + ", ".join(result["ignored_beads"]),
            ))
        if result.get("foreign_beads"):
            lines.append(_line(
                label, "Beads",
                "Fremde Vorgänge nach dem Einfrieren geändert: "
                + ", ".join(result["foreign_beads"]),
            ))
        update = result.get("update", {})
        actor = (row.get("actor") or "").partition(" (")[0]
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
                if check.get("status") == "deferred":
                    outcome = "zurückgestellt"
                lines.append(_line(
                    label, "Tests", f"{check['name']} {outcome}"
                ))
        elif row["event"] == "blocked":
            lines += _wrapped(
                label, actor,
                f"{row['event']}: {update['feedback']}",
            )
        elif not (actor == "Mensch" and row["event"] == resumed_event):
            lines.append(_line(
                label, actor, str(row["event"])
            ))
        resumed_event = None
        if "count_round" in row["actions"]:
            round_id += 1
    if status["status"] == "finished":
        # Nicht status["reason"]: Das nennt ohne Haltegrund auch den
        # Fehler des letzten Artefakts.
        integration = data.get("integration") or {}
        lines.append(_line(
            "Abschluss", "", record["halt_reason"]
            or integration.get("detail") or status["state"],
        ))
    else:
        reason = status["reason"] or status["status"]
        if status["status"] == "aborted":
            reason = f"aborted: {reason}"
        lines.append(_line("Halt", "", reason))
    for group, tokens in sorted(
        status["usage"].get("tokens_by_group", {}).items()
    ):
        lines.append(_line(
            "Verbrauch", "", f"{group}: {tokens} frische Tokens"
        ))
    for call in status["usage"].get("upper_bound_calls", []):
        lines += _wrapped("Verbrauch", "", (
            f"{call['note']} ({call['cost_usd']:g} USD): "
            f"{call['call_id']}"
        ))
    for call in CallLedger(store).usage_report().calls:
        if call.cost_session_missing:
            lines += _wrapped(
                "Verbrauch", "", f"{call.call_id}: "
                "Sitzung fehlt, Kosten voll gezählt",
            )
    return [
        f"Lauf {store.run_id}: {status['status']} nach "
        f"{round_id} {'Runde' if round_id == 1 else 'Runden'}",
        *lines,
    ]


def _timeline(events: list[dict], data: dict) -> list[tuple[str, dict]]:
    """Kanten in der Reihenfolge des Protokolls; jede Fortsetzung steht
    hinter der letzten Kante vor ihr (``after_line``). Die Uhr ordnet
    nur Läufe, deren Fortsetzungen diese Angabe noch nicht tragen: Sie
    kann in Containern und VMs zurückspringen."""
    resumptions = data.get("resumptions", [])
    if not all("after_line" in row for row in resumptions):
        entries = [
            *(("event", row) for row in events),
            *(("resume", row) for row in resumptions),
        ]
        return sorted(
            entries,
            key=lambda entry: datetime.fromisoformat(entry[1]["ts"]),
        )
    placed = [
        ((row["line"], 0, 0), ("event", row)) for row in events
    ] + [
        ((row["after_line"], 1, index), ("resume", row))
        for index, row in enumerate(resumptions)
    ]
    return [
        entry for _, entry in sorted(placed, key=lambda item: item[0])
    ]
