"""Profil-Daten und Executoren für den paketneutralen Ausführer.

Rollentabellen wählen deklarierte Executoren. Ablaufgrenzen bleiben
Eingaben für ``limits.resolve``; deren Schema gehört dem Paket.
Mock-Antworten sind Texte für ``ask``, einschließlich ``{attempt}``.
"""

from __future__ import annotations

import hashlib
import math
import sys
import tomllib
from copy import deepcopy
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path

from jsonschema import Draft202012Validator, validators

from ki_dev.adapter import manual, mock
from ki_dev.adapter.agent import AgentSession
from ki_dev.adapter.contract import TurnExecutor
from ki_dev.adapter.executors import (
    Access,
    Effort,
    ExecutorSpec,
    ProcessRunner,
    build_executor,
    cli_transports,
)
from ki_dev.adapter.executors.contract import TurnBudget
from ki_dev.adapter.registry import executor_specs
from ki_dev.flow.binding import OpParams
from ki_dev.run_store import RunStore
from ki_dev.runner.container import container_process
from ki_dev.runner.limits import (
    COUNT,
    ROLE_DEFAULTS,
    ROLE_SCHEMA,
    RUN_DEFAULTS,
    RUN_SCHEMA,
)
from ki_dev.runner.profile_params import OVERRIDE_SCHEMA, ProfileError
from ki_dev.usage_accounting import metadata

DEFAULT_CHECK_TIMEOUT_S = 360.0


# JSON Schema zählt auch 1.0 als integer; die Python-Verträge der
# Rollengrenzen verlangen dagegen int, damit CLI-Zähler gültig bleiben.
_ProfileValidator = validators.extend(
    Draft202012Validator,
    type_checker=Draft202012Validator.TYPE_CHECKER.redefine(
        "integer", lambda _checker, value: type(value) is int
    ),
)


@dataclass(frozen=True)
class Profile:
    path: Path
    sha256: str
    workdir: Path
    access_profile: str
    roles: dict[str, dict]
    limits: dict
    container: dict | None
    finalization: dict
    tests: list[dict]
    usage_task: dict[str, str] | None = None
    recheck: dict | None = None
    params: dict[str, OpParams] = field(default_factory=dict)


_TEXT = {"type": "string", "pattern": r"\S"}
_TEXTS = {"type": "array", "items": _TEXT}
_POSITIVE = {"type": "number", "exclusiveMinimum": 0}
_CONTAINER = {
    "type": "object",
    "additionalProperties": False,
    "properties": {"launcher": _TEXT, "references": _TEXTS},
}
_FINALIZATION = {
    "type": "object",
    "additionalProperties": False,
    "required": ["target_workdir", "target_ref", "commit_message"],
    "properties": dict.fromkeys(
        ("target_workdir", "target_ref", "commit_message", "data_mode"),
        _TEXT,
    ),
}
_COMMAND_FIELDS = {
    "argv": {**_TEXTS, "minItems": 1},
    "timeout_s": _POSITIVE,
}
# Prüfstufen wie ``Stage`` des Vorlaufs (ops darf hier nicht
# importiert werden); tests/test_runner_profile.py hält beide gleich.
_STAGE = {"enum": ["round", "final"]}
_CHECK = {
    "type": "object",
    "additionalProperties": False,
    "required": ["name", "argv"],
    "properties": {"name": _TEXT, **_COMMAND_FIELDS, "stage": _STAGE},
}
_RECHECK = {
    "type": "object",
    "additionalProperties": False,
    "required": ["argv"],
    "properties": {**_COMMAND_FIELDS, "stdin_file": _TEXT},
}


def _partial(schema: dict) -> dict:
    return {k: v for k, v in schema.items() if k != "required"}


def _role_schema(specs: dict) -> dict:
    return {
        "type": "object",
        "required": ["executor"],
        "properties": {"executor": {"enum": sorted(specs)}},
        "allOf": [
            {
                "if": {
                    "required": ["executor"],
                    "properties": {"executor": {"const": name}},
                },
                "then": _role_fields(spec),
            }
            for name, spec in sorted(specs.items())
        ],
    }


def _role_fields(spec: ExecutorSpec) -> dict:
    properties = {
        "executor": {"const": spec.name},
        **ROLE_SCHEMA["properties"],
        "timeout_s": _POSITIVE,
    }
    required = []
    if spec.transport in cli_transports():
        required = ["model", "effort"]
        properties.update({
            "session_id": _TEXT,
            "model": _TEXT,
            "effort": {"enum": [item.value for item in Effort]},
            "executable": _TEXT,
        })
    elif spec.transport == mock.NAME:
        properties["answers"] = {
            "type": "array", "items": {"type": "string"}
        }
        properties["file"] = _TEXT
    elif spec.transport not in (manual.CONSOLE, manual.INBOX):
        raise ProfileError(f"executor.{spec.name}: transport")
    return {
        "additionalProperties": False,
        "required": required,
        "properties": properties,
    }


def profile_schema() -> dict:
    """Bekannte Metadaten und freie Rollennamen mit Executor-Schema."""
    return {
        "type": "object",
        "required": ["workdir", "access_profile", "finalization"],
        "properties": {
            "workdir": _TEXT,
            "access_profile": {"enum": [a.value for a in Access]},
            "limits": _partial(RUN_SCHEMA),
            "flow_limits": {
                "type": "object", "additionalProperties": COUNT
            },
            "params": OVERRIDE_SCHEMA,
            "container": _CONTAINER,
            "finalization": _FINALIZATION,
            "tests": {"type": "array", "items": _CHECK},
            "recheck": _RECHECK,
            "usage_task": {
                "type": "object",
                "additionalProperties": False,
                "required": [
                    "bead_id", "task_revision", "family_id",
                    "family_revision",
                ],
                "properties": dict.fromkeys(
                    ("bead_id", "task_revision", "family_id",
                     "family_revision", "parent_bead_id"),
                    {"type": "string"},
                ),
            },
            "safety_limits": {"not": {}},
        },
        "additionalProperties": _role_schema(executor_specs()),
        "if": {"properties": {"access_profile": {"const": "host"}}},
        "then": {"properties": {"container": {"not": {},
            "$comment": 'bei access_profile "host" unzulässig'}}},
    }


def _finite(value: object, path: str = "") -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            _finite(item, f"{path}.{key}" if path else key)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _finite(item, f"{path}.{index}")
    elif isinstance(value, float) and not math.isfinite(value):
        raise ProfileError(f"{path}: finite")


def _validate(raw: dict, schema: dict) -> None:
    _finite(raw)
    errors = sorted(
        _ProfileValidator(schema).iter_errors(raw),
        key=lambda e: list(map(str, e.absolute_path)),
    )
    if not errors:
        return
    error = errors[0]
    parts = list(map(str, error.absolute_path))
    if error.validator == "additionalProperties":
        extra = set(error.instance) - set(
            error.schema.get("properties", {})
        )
        parts.append(sorted(extra)[0])
    elif error.validator == "required":
        parts.append(next(
            k for k in error.validator_value if k not in error.instance
        ))
    path = ".".join(parts) or "$"
    # Konvention: "$comment" einer Schemaregel nennt den Fehlergrund.
    reason = error.schema.get("$comment", error.validator)
    raise ProfileError(f"{path}: {reason}")


def check_command_timeouts(
    tests: list[dict], recheck: dict | None
) -> None:
    """Zeitgrenzen geladener und wiederhergestellter Befehle prüfen."""
    commands = [
        (f"tests.{index}.timeout_s", item)
        for index, item in enumerate(tests)
    ]
    if recheck is not None:
        commands.append(("recheck.timeout_s", recheck))
    for path, command in commands:
        if "timeout_s" in command:
            try:
                finite = math.isfinite(command["timeout_s"])
            except OverflowError:
                finite = False
            if not finite:
                raise ProfileError(f"{path}: finite")


def load_profile(path: Path) -> Profile:
    """TOML lesen, prüfen und Grenzen des Gerüsts vervollständigen."""
    path = Path(path)
    try:
        data = path.read_bytes()
        raw = tomllib.loads(data.decode("utf-8"))
    except OSError:
        raise ProfileError("$: read") from None
    except (UnicodeDecodeError, tomllib.TOMLDecodeError):
        raise ProfileError("$: TOML") from None
    schema = profile_schema()
    _validate(raw, schema)
    check_command_timeouts(raw.get("tests", []), raw.get("recheck"))
    if "container" in raw and "references" in raw["container"]:
        raw["container"]["references"] = [
            str(Path(value).expanduser().resolve())
            for value in raw["container"]["references"]
        ]
    metadata = schema["properties"]
    roles = {
        name: {
            **ROLE_DEFAULTS,
            "timeout_s": TurnBudget().timeout_s,
            **value,
        }
        for name, value in raw.items() if name not in metadata
    }
    values = {
        "run": {**RUN_DEFAULTS, **raw.get("limits", {})},
        "role": {
            name: {k: value[k] for k in ROLE_DEFAULTS}
            for name, value in roles.items()
        },
        "flow": raw.get("flow_limits", {}),
    }
    return Profile(
        path=path,
        sha256=hashlib.sha256(data).hexdigest(),
        workdir=Path(raw["workdir"]).expanduser(),
        access_profile=raw["access_profile"],
        roles=roles,
        limits=values,
        container=raw.get("container"),
        finalization=raw["finalization"],
        tests=raw.get("tests", []),
        usage_task=_usage_task(raw.get("usage_task")),
        recheck=(
            {"timeout_s": DEFAULT_CHECK_TIMEOUT_S, **raw["recheck"]}
            if "recheck" in raw else None
        ),
        params=raw.get("params", {}),
    )


def limits(profile: Profile) -> dict:
    """Unabhängige Eingabe mit run, role, flow für limits.resolve."""
    return deepcopy(profile.limits)


def executors(
    profile: Profile, store: RunStore, *, process: ProcessRunner | None
) -> dict[str, TurnExecutor]:
    """Executor je Rolle mit dem Prozess aus dem Profil."""
    process = container_process(profile.container) or process
    specs = executor_specs()
    return {
        role: _executor(value, role, specs[value["executor"]],
                        store, process)
        for role, value in profile.roles.items()
    }


def _executor(
    value: dict,
    role: str,
    spec: ExecutorSpec,
    store: RunStore,
    process: ProcessRunner | None,
) -> TurnExecutor:
    if spec.transport == mock.NAME:
        directory = store.run_dir / "mock" / role
        position = len(list(directory.glob("*.json")))
        return mock.MockAnswers(
            spec, list(value.get("answers", [])),
            file=value.get("file"),
            position=position, run_id=store.run_id,
            save_position=lambda index: store._write_once(
                directory / f"{index:08d}.json", {"position": index}
            ),
        )
    if spec.transport in (manual.CONSOLE, manual.INBOX):
        transport = (
            manual.Inbox(store.run_dir / "inbox")
            if spec.transport == manual.INBOX else manual.Console(
                write=_stdout,
                stdin=lambda: sys.stdin.buffer,
                notice=_stderr,
            )
        )
        return manual.ManualRelay(transport, role, spec)
    kwargs = {"timeout_s": value["timeout_s"]}
    if process is not None:
        kwargs["runner"] = process
    if "executable" in value:
        kwargs["executable"] = value["executable"]
    session = value.get("session_id")
    return AgentSession(
        executor=build_executor(spec.transport, **kwargs),
        session_id=session or store.load_session(role, spec.name),
        model=value["model"],
        effort=Effort(value["effort"]),
        budget=TurnBudget(**{
            name: value[name]
            for name in (*ROLE_DEFAULTS, "timeout_s")
        }),
        spec=spec,
        on_session=None if session else partial(
            store.save_session, role, spec.name
        ),
    )


def _stdout(text: str) -> None:
    print(text, end="" if text.endswith("\n") else "\n", flush=True)


def _stderr(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


def _usage_task(binding: dict | None) -> dict[str, str] | None:
    """Explizite Aufgabenbindung mit denselben Metadatenregeln."""
    if binding is None:
        return None
    result = {}
    for key, value in binding.items():
        try:
            result[key] = metadata(value)
        except ValueError as exc:
            raise ProfileError(f"usage_task.{key}: {exc}") from exc
    return result
