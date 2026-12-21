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
from typing import Annotated

import typer
from jsonschema import Draft202012Validator
from rich.console import Console
from rich.text import Text

from ki_dev.adapter.registry import executor_specs
from ki_dev.config_sources import ConfigSource
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner.abandon import abandon_interrupted
from ki_dev.runner.adapter_option import apply
from ki_dev.runner.adapter_option import resolve as resolve_adapter
from ki_dev.runner.beads_base import beads_drift, data_base
from ki_dev.runner.call_schema import role_of
from ki_dev.runner.container import agent_image
from ki_dev.runner.halt_questions import ANSWERS, check_answers
from ki_dev.runner.history import status_document
from ki_dev.runner.limits import ROLE_DEFAULTS, resolve
from ki_dev.runner.pre_turn import retry_blocker
from ki_dev.runner.profile import (
    Profile,
    ProfileError,
    check_command_timeouts,
    limits,
    load_profile,
)
from ki_dev.runner.profile_params import validate_params
from ki_dev.runner.record_contract import AGENT_IMAGE
from ki_dev.runner.resume_checks import answer_retry, check_uncertain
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


def check_source_halt(flow, record: dict, next_step_lines) -> None:
    """Quellhalt mit seinen Folgeschritten abweisen."""
    if (record["status"] == "awaiting_input"
            and flow.state(record["state"]).kind == "source"):
        lines = next_step_lines(
            flow, record["state"], record["data"]["bead_id"]
        )
        raise SourceHaltError(
            "Quellhalt: Bead ergänzen und einen neuen Lauf starten; "
            "dieser Lauf endet ohne Integration.\n" + "\n".join(lines)
        )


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
    if not Draft202012Validator(AGENT_IMAGE).is_valid(image):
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
    # Gleichzeitigkeit ändert nur das Tempo, nicht die Prüfungen.
    return replace(
        old, path=new.path, sha256=new.sha256,
        roles=deepcopy(new.roles), limits=limits(new),
        preflight_parallel=new.preflight_parallel,
    )


def run_flow_limits(profile: Profile, runner) -> dict:
    """Aufgelöste Ablaufgrenzen (``limits.flow``) des Profils, bevor
    der Lauf startet: für die Übergaben, ein Fehler hält vor dem
    ersten Aufruf."""
    return resolve(
        limits(profile), runner.roles, runner.flow_limits,
        runner.flow_limits_schema, phases=runner.phases,
    )["flow"]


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


class _Answer:
    """Eine mitgegebene Boten-Antwort, danach wieder der Executor."""

    locks_subagents = False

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


ABANDON = Annotated[
    bool, typer.Option(
        "--abandon-interrupted",
        help="Abgebrochenen Aufruf ohne Änderung erneut starten.",
    ),
]


def resume_run(
    flow, store: RunStore, profile_name: str | None,
    answer: str | None, accept_beads: str | None,
    reconcile_result: Path | None,
    *, build, read_issue, next_step_lines,
    extra: Mapping[str, tuple[str, ...]],
    skip: Mapping[str, str],
    adapter: list[str] | None = None,
    abandon: bool = False,
) -> dict:
    """CLI-Verbindung zum selben PackageRunner wie beim Start."""
    record = store.load_record()
    if not isinstance(record, dict):
        raise RunStoreError(f"Lauf {store.run_id}: Datensatz fehlt")
    status = record["status"]
    check_uncertain(
        status, abandon, reconcile_result,
        any(value is not None
            for value in (answer, profile_name, accept_beads))
        or bool(extra or skip or adapter),
    )
    old = _stored(store, record) if adapter else None
    overrides = resolve_adapter(adapter, old.roles) if old else {}
    check_source_halt(flow, record, next_step_lines)
    retry = answer_retry(store, record, answer)
    if status == "finished":
        return status_document(store)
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
        runner, rendering = build(
            flow, apply(profile, {
                **record["data"].get("adapter_overrides", {}),
                **overrides,
            }), store, issue, image=image, extra=extra, skip=skip,
        )

        def prepare(current):
            if (current.status != status
                    or current.data.get("profile")
                    != record["data"].get("profile")
                    or retry and retry_blocker(
                        store, status=current.status,
                        pending=current.model.pending,
                        line=current.line,
                    ) is not None):
                raise RunStoreError("Laufdaten inzwischen verändert")
            missing = not retry and _prepare_answer(current, answer)
            # Unter derselben Schreibsperre wie die Fortsetzung.
            beads, base = None, data_base(current.data)
            if current.status not in {"finished", "uncertain"}:
                beads = beads_drift(
                    store, flow, current.state, current.data,
                    current.model.pending, accept_beads, Path.cwd(),
                )
            # Nur eine übernommene Drift verschiebt die Basis; sie
            # ersetzt die Antwort an einem Halt ohne Antwortvertrag.
            if missing and data_base(current.data) == base:
                raise ValueError(ANSWER_MISSING)
            updated = resolve(
                limits(profile), current.roles, current.flow_limits,
                current.flow_limits_schema, phases=current.phases,
            ) if profile_name is not None else current.model.limits
            rendering.use_flow_limits(updated["flow"])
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

        if abandon:
            runner.abandon(abandon_interrupted(Path.cwd()))
        elif reconcile_result is not None:
            try:
                runner.reconcile(artifact)
            except SafetyStop as exc:
                raise ValueError(f"usage: {exc}") from exc
        elif status == "start_failed":
            runner.retry(prepare=prepare)
        elif status in {"paused_interactive", "waiting"}:
            runner.answer(prepare=prepare)
        else:
            runner.resume(prepare=prepare)
    return status_document(store)


ANSWER_MISSING = "Lauf wartet auf eine Antwort: --answer"


def _prepare_answer(current, answer: str | None) -> bool:
    """Antwort am Halt prüfen und bereitstellen. ``True``: An einem Halt
    ohne Antwortvertrag fehlt sie; erst die Beads-Prüfung entscheidet,
    ob eine Übernahme mit --accept-beads sie ersetzt."""
    flow, state, status = current.flow, current.state, current.status
    if status in {"paused_interactive", "start_failed"}:
        schema = escalation_answer_schema(
            flow, state, status, current._halt_reason(),
            current.model.pending,
        )
        if schema is not None:
            validate_escalation_answer(
                answer, schema, flow, state, current.model,
                current.store.run_id,
            )
            return False
        if answer is None:
            if (status == "paused_interactive"
                    and not answers_in_halt(flow, state, status)):
                return True
            raise ValueError(ANSWER_MISSING)
        if not answer.strip():
            raise ValueError("Antwort darf nicht leer sein")
    if answer is None or not answers_in_halt(flow, state, status):
        return False
    role = role_of(flow, state)
    schema = current.turns.output_schemas.get(state)
    if role is None and schema is not None:
        validate_state_answer(
            answer, schema, flow, state, current.model
        )
        check_answers(
            flow.state(state), current.data,
            json.loads(answer).get(ANSWERS, []),
        )
    if status == "awaiting_input" or schema is not None:
        executors = current.turns.executors
        executors[role] = _Answer(answer, executors, role)
    return False
