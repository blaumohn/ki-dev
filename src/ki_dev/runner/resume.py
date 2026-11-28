"""Fortsetzung: wirksames Profil, Grenzwechsel und Beads-Bestätigung.

Profil-Daten werden beim Start im Datensatz eingefroren. Das Manifest
bleibt der unveränderliche Nachweis des ursprünglichen Profils.
"""

import json
import os
from collections.abc import Mapping
from contextlib import chdir
from copy import deepcopy
from dataclasses import asdict, replace
from datetime import UTC, datetime
from pathlib import Path

from jsonschema import Draft202012Validator
from rich.console import Console
from rich.text import Text

from ki_dev.adapter.registry import executor_specs
from ki_dev.config_sources import ConfigSource
from ki_dev.deltas import (
    ChangeMedium,
    RefBoundary,
    VcsRef,
    build_beads_delta,
    capture_beads_ref,
)
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner.adapter_option import apply
from ki_dev.runner.adapter_option import resolve as resolve_adapter
from ki_dev.runner.container import agent_image
from ki_dev.runner.dispatch import role_of
from ki_dev.runner.history import status_document
from ki_dev.runner.limits import ROLE_DEFAULTS, resolve
from ki_dev.runner.profile import (
    Profile,
    ProfileError,
    check_command_timeouts,
    limits,
    load_profile,
)
from ki_dev.runner.profile_params import validate_params
from ki_dev.runner.profile_roles import TEXT
from ki_dev.runner.safety import SafetyStop
from ki_dev.runner.session_handoff import (
    answers_in_halt,
    escalation_answer_schema,
    reject_json_constant,
    validate_escalation_answer,
    validate_state_answer,
)


class SourceHaltError(ValueError):
    """Der Quellhalt kann nicht über resume fortgesetzt werden."""


# Profile liegen je Projekt unter .ki-dev/profiles/NAME.toml; ohne
# --profile gilt NAME = default.
PROFILE_DIR = Path(".ki-dev/profiles")
CONFIG_SOURCE = ConfigSource(
    "-f implement",
    "--profile NAME → .ki-dev/profiles/NAME.toml",
    path=PROFILE_DIR / "default.toml",
)


def profile_path(name: str) -> Path:
    """Datei oder Profilname relativ zum Aufruf auflösen."""
    path = (
        Path(name) if "/" in name or name.endswith(".toml")
        else PROFILE_DIR / f"{name}.toml"
    )
    return path.resolve()


def snapshot(profile: Profile) -> dict:
    """JSON-fähige Kopie aller wirksamen Profil-Daten."""
    values = asdict(profile)
    values["path"] = str(profile.path)
    values["workdir"] = str(profile.workdir.resolve())
    return values


def _stored(store: RunStore, record: dict) -> Profile:
    values = record["data"].get("profile")
    if values is not None:
        values = deepcopy(values)
        check_command_timeouts(values["tests"], values.get("recheck"),
                               values.get("prepare", []))
        for name in ("path", "workdir"):
            values[name] = Path(values[name])
        return Profile(**values)
    # Altläufe hatten nur den Profilnachweis im Manifest. Nur die
    # unveränderte Datei kann ihre ursprünglichen Daten belegen.
    proof = store.load_manifest()["profile"]
    profile = load_profile(Path(proof["path"]))
    if profile.sha256 != proof["sha256"]:
        raise ProfileError(
            "Ursprüngliches Profil fehlt im Datensatz; "
            "Manifest-Profil wurde verändert"
        )
    return replace(profile, workdir=profile.workdir.resolve())


def _agent_image(
    record: dict, stored: Profile, environ: Mapping[str, str]
) -> str | None:
    """Festgehaltenes Image des Laufs; ohne Container-Tabelle keins."""
    if stored.container is None:
        return None
    task = record["data"].get("task", {})
    if "agent_image" not in task:
        # Altläufe vor dem Festhalten: dieselbe Regel wie beim Start,
        # ohne Rückschreiben.
        return agent_image(stored.container, environ)
    image = task["agent_image"]
    if not Draft202012Validator(TEXT).is_valid(image):
        raise RunStoreError(
            "task.agent_image: nichtleerer Text erwartet"
        )
    return image


def refresh(old: Profile, new: Profile) -> Profile:
    """Nur Grenzwerte austauschen; Identität und Ausführung bewahren."""
    for name in ("workdir", "access_profile", "container", "params",
                 "finalization", "tests", "usage_task", "prepare",
                 "ignored_files"):
        before, after = getattr(old, name), getattr(new, name)
        if name == "workdir":
            before, after = before.resolve(), after.resolve()
        if before != after:
            raise ProfileError(f"{name}: anderer Lauf")
    if old.roles.keys() != new.roles.keys():
        raise ProfileError("roles: anderer Lauf")
    mutable = {*ROLE_DEFAULTS, "timeout_s"}
    for role in old.roles:
        for field in ("executor", "model"):
            if old.roles[role].get(field) != new.roles[role].get(field):
                raise ProfileError(f"{role}.{field}: anderer Lauf")
        for field in old.roles[role].keys() | new.roles[role].keys():
            if field in mutable:
                continue
            if old.roles[role].get(field) != new.roles[role].get(field):
                raise ProfileError(f"{role}.{field}: anderer Lauf")
    return replace(
        old, path=new.path, sha256=new.sha256,
        roles=deepcopy(new.roles), limits=limits(new),
    )


def _changes(before: dict, after: dict, prefix="") -> list[str]:
    result = []
    for key in sorted(before.keys() | after.keys()):
        name = f"{prefix}.{key}" if prefix else key
        old, new = before.get(key), after.get(key)
        if isinstance(old, dict) and isinstance(new, dict):
            result += _changes(old, new, name)
        elif old != new:
            result.append(f"{name} {old} → {new}")
    return result


def _beads(
    store: RunStore, data: dict, accepted: str | None
) -> str | None:
    refs = data.get("run_base")
    base = refs.get("beads") if isinstance(refs, dict) else None
    if base is None:
        return None
    try:
        now = capture_beads_ref(Path.cwd())
        if now.value == base["value"]:
            return None
        delta = build_beads_delta(
            Path.cwd(), RefBoundary(
                VcsRef(ChangeMedium.BEADS, base["value"]), now
            ),
        )
    except Exception as exc:
        raise RunStoreError(
            f"Beads-Stand nicht prüfbar: {exc}"
        ) from exc
    scope = data.get("task", {}).get("beads_read_set")
    changed = {item.issue_id for item in delta.issues}
    if (scope is not None and not changed.intersection(scope)
            and accepted != now.value):
        ids = sorted(changed)
        store.write_message(f"beads-ignored-{now.value}", {
            "kind": "beads_ignored", "base": base["value"],
            "result": now.value, "issue_ids": ids,
        })
        return "Fremde Vorgänge geändert: " + ", ".join(ids)
    if accepted != now.value:
        raise RunStoreError(
            "Beads geändert seit der Laufbasis:\n"
            f"{delta.summary}\n"
            f"Übernehmen mit: --accept-beads {now.value}"
        )
    store.write_handoff(f"beads-accepted-{now.value}", {
        "base": base["value"], "result": now.value,
        "summary": delta.summary,
    })
    data["changed_beads"] = [item.issue_id for item in delta.issues]
    for name in ("run_base", "round_base", "reviewed_refs"):
        if data.get(name) is not None:
            data[name] = {**data[name], "beads": asdict(now)}
    return ", ".join(sorted(changed))


class _Answer:
    """Eine mitgegebene Boten-Antwort, danach wieder der Executor."""

    def __init__(self, answer, executors, role):
        self.answer = answer
        self.executors, self.role = executors, role
        self.executor = executors[role]
        self.spec = executor_specs()["manual"]

    def ask(self, _request):
        # Dispatch behält für diese Antwort den manuellen Bearbeiter;
        # erst die nächste Übergabe verwendet wieder den Executor.
        self.executors[self.role] = self.executor
        return self.answer


def resume_run(
    flow, store: RunStore, profile_name: str | None,
    answer: str | None, accept_beads: str | None,
    reconcile_result: Path | None,
    *, build, read_issue, next_step_lines,
    extra: Mapping[str, tuple[str, ...]],
    skip: Mapping[str, str],
    adapter: list[str] | None = None,
) -> dict:
    """CLI-Verbindung zum selben PackageRunner wie beim Start."""
    record = store.load_record()
    if not isinstance(record, dict):
        raise RunStoreError(f"Lauf {store.run_id}: Datensatz fehlt")
    old = _stored(store, record) if adapter else None
    overrides = resolve_adapter(adapter, old.roles) if old else {}
    status = record["status"]
    if (status == "awaiting_input"
            and flow.state(record["state"]).kind == "source"):
        lines = next_step_lines(
            flow, record["state"], record["data"]["bead_id"]
        )
        raise SourceHaltError(
            "Quellhalt: Bead ergänzen und einen neuen Lauf starten; "
            "dieser Lauf endet ohne Integration.\n" + "\n".join(lines)
        )
    if reconcile_result is not None and status != "uncertain":
        raise RunStoreError("Lauf wartet nicht auf einen Abgleich")
    if reconcile_result is not None and (
        any(value is not None
            for value in (answer, profile_name, accept_beads))
        or extra or skip or adapter
    ):
        raise ValueError(
            "Abgleich nicht mit Antwort, Profil, Beads oder "
            "Vorlaufoptionen mischen"
        )
    if (status != "paused_interactive"
            and answer is not None and not answer.strip()):
        raise ValueError("Antwort darf nicht leer sein")
    if answer is not None and status not in {
        "paused_interactive", "waiting", "awaiting_input", "stopped",
    }:
        raise ValueError(f"Antwort passt nicht zum Laufstatus {status}")
    if answer is None and status == "waiting":
        raise ValueError("Lauf wartet auf eine Antwort: --answer")
    if status == "finished":
        return status_document(store)
    if status == "uncertain" and reconcile_result is None:
        raise RunStoreError(
            "Lauf wartet auf einen Abgleich: --reconcile-result DATEI"
        )
    artifact = None
    if reconcile_result is not None:
        try:
            artifact = json.loads(
                reconcile_result.read_text(encoding="utf-8"),
                parse_constant=reject_json_constant,
            )
        except (OSError, UnicodeError, ValueError) as exc:
            raise ValueError(f"{reconcile_result}: {exc}") from exc
    old = old or _stored(store, record)
    image = _agent_image(record, old, os.environ)
    profile = old
    if profile_name is not None:
        profile = load_profile(profile_path(profile_name))
    validate_params(profile.params, flow.bindings)
    if profile is not old:
        profile = refresh(old, profile)
    with chdir(profile.workdir):
        issue = read_issue(record["data"]["bead_id"], Path.cwd())
        runner = build(
            flow, apply(profile, {
                **record["data"].get("adapter_overrides", {}),
                **overrides,
            }), store, issue, image=image, extra=extra, skip=skip,
        )

        def prepare(current):
            if (current.status != status
                    or current.data.get("profile")
                    != record["data"].get("profile")):
                raise RunStoreError("Laufdaten inzwischen verändert")
            _prepare_answer(current, answer)
            # Unter derselben Schreibsperre wie die Fortsetzung.
            beads = None
            if current.status not in {"finished", "uncertain"}:
                beads = _beads(store, current.data, accept_beads)
            updated = resolve(
                limits(profile), current.roles, current.flow_limits,
                current.flow_limits_schema,
            ) if profile_name is not None else current.model.limits
            changes = _changes(current.model.limits, updated, "limits")
            for role in old.roles:
                before = old.roles[role]["timeout_s"]
                after = profile.roles[role]["timeout_s"]
                if before != after:
                    changes.append(
                        f"{role}.timeout_s {before} → {after}"
                    )
            current.model.limits = updated
            current.data["profile"] = snapshot(profile)
            current.data["preflight"] = {
                "extra": dict(extra), "skip": dict(skip),
            }
            if answer is not None:
                current.data["feedback"] = answer
            if (changes or beads is not None or answer is not None
                    or profile_name is not None
                    or extra or skip):
                events = store.load_events()
                document = {
                    "ts": datetime.now(UTC).isoformat(),
                    # Stelle im Ereignisprotokoll: ordnet die
                    # Fortsetzung im Verlauf, unabhängig von der Uhr.
                    "after_line": events[-1]["line"] if events else 0,
                    "profile_sha256": profile.sha256,
                    "changes": changes, "answer": answer,
                    "preflight": current.data["preflight"],
                }
                if beads is not None:
                    document["beads"] = beads
                current.data.setdefault("resumptions", []).append(
                    document
                )
                store.write_message(
                    f"resume-{len(current.data['resumptions']):06d}",
                    document,
                )
            for change in changes:
                Console(stderr=True).print(Text(change), soft_wrap=True)

        if reconcile_result is not None:
            try:
                runner.reconcile(artifact)
            except SafetyStop as exc:
                raise ValueError(f"usage: {exc}") from exc
        elif status in {"paused_interactive", "waiting"}:
            runner.answer(prepare=prepare)
        else:
            runner.resume(prepare=prepare)
    return status_document(store)


def _prepare_answer(current, answer: str | None) -> None:
    flow, state, status = current.flow, current.state, current.status
    if status == "paused_interactive":
        schema = escalation_answer_schema(
            flow, state, status, current._halt_reason(),
            current.model.pending,
        )
        if schema is not None:
            validate_escalation_answer(
                answer, schema, flow, state, current.model,
                current.store.run_id,
            )
            return
        if answer is None:
            raise ValueError("Lauf wartet auf eine Antwort: --answer")
        if not answer.strip():
            raise ValueError("Antwort darf nicht leer sein")
    if answer is None or not answers_in_halt(flow, state, status):
        return
    role = role_of(flow, state)
    schema = current.turns.output_schemas.get(state)
    if role is None and schema is not None:
        validate_state_answer(
            answer, schema, flow, state, current.model
        )
    if status == "awaiting_input" or schema is not None:
        executors = current.turns.executors
        executors[role] = _Answer(answer, executors, role)
