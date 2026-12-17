"""Ablagevertrag des Paket-Ausführers: Datensatz, Artefakt und die
Ergänzung der Laufgrenzen von Altläufen."""

from ki_dev.flow.binding import validate
from ki_dev.runner.limits import COUNT, RUN_DEFAULTS, RUN_SCHEMA


def record_limits(record: dict) -> dict:
    """Bei Altläufen die Schrittgrenze aus dem Datensatz übernehmen und
    fehlende Kontingentrichtlinien mit ihren Standardwerten ergänzen
    (Läufe vor ``unmeasured_quota`` oder ``quota_wait_max_s``)."""
    limits = record["limits"]
    run = limits.get("run")
    if isinstance(run, dict):
        legacy = {name: RUN_DEFAULTS[name] for name in _QUOTA_POLICY}
        if "max_steps" in record:
            legacy["max_steps"] = record["max_steps"]
        run = {**legacy, **run}
    validate(
        run,
        {
            "type": "object",
            "required": ["max_steps", *_QUOTA_POLICY],
            "properties": {
                "max_steps": COUNT,
                **{
                    name: RUN_SCHEMA["properties"][name]
                    for name in _QUOTA_POLICY
                },
            },
        },
        "record.limits.run", property_paths=True,
    )
    return {**limits, "run": run}


_QUOTA_POLICY = (
    "claude_quota_max_age_s", "unmeasured_quota", "quota_wait_max_s",
)


AGENT_IMAGE = {"type": "string", "pattern": r"\S"}
"""Festgehaltenes Image eines Laufs (``data.task.agent_image``)."""


RECORD_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "flow",
        "digest",
        "machine",
        "pending",
        "data",
        "limits",
        "halt_reason",
        "revision",
        "line",
        "attempts",
    ],
    "properties": {
        "flow": {"type": "string"},
        "status": {"type": "string"},
        "state": {"type": "string"},
        "digest": {"type": "string"},
        "machine": {"type": "object"},
        "data": {"type": "object"},
        "limits": {"type": "object"},
        "halt_reason": {
            "anyOf": [{"type": "null"}, {"type": "string"}]
        },
        "pending": {
            "anyOf": [
                {"type": "null"},
                {
                    "type": "object",
                    "additionalProperties": False,
                    "required": [
                        "id",
                        "kind",
                        "repeatable",
                        "attempt",
                        "call_id",
                        "process_retry",
                        "protocol_attempt",
                    ],
                    "properties": {
                        "process_retry": {
                            "type": "integer", "minimum": 0,
                        },
                        "protocol_attempt": {
                            "type": "integer", "minimum": 0,
                        },
                        "id": {
                            "type": "string",
                            "pattern": r"^op-[0-9]{8,}$",
                        },
                        "kind": {"type": "string"},
                        "repeatable": {"type": "boolean"},
                        "attempt": {
                            "anyOf": [
                                {"type": "null"},
                                {"type": "string"},
                            ]
                        },
                        "call_id": {
                            "anyOf": [
                                {"type": "null"},
                                {"type": "string", "minLength": 1},
                            ]
                        },
                    },
                },
            ]
        },
        "revision": {"type": "integer", "minimum": 0},
        "line": {"type": "integer", "minimum": 0},
        "attempts": {"type": "integer", "minimum": 0},
        "max_steps": COUNT,  # Ablageformat der Altläufe
        # beide fehlen in Altläufen
        "quota_waited_s": {"type": "integer", "minimum": 0},
        "quota_wait": {
            "type": ["object", "null"],
            "additionalProperties": False,
            "required": ["role", "until"],
            "properties": {
                "role": {"type": "string", "minLength": 1},
                "until": {"type": "integer"},
            },
        },
        # fehlt in Altläufen
        "context_pauses": {
            "type": "object",
            "additionalProperties": {
                "type": "object",
                "additionalProperties": False,
                "required": ["count", "session"],
                "properties": {
                    "count": COUNT,
                    "session": {"type": "string", "minLength": 1},
                },
            },
        },
    },
}


ARTIFACT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "result": {},
        "failed": {
            "type": "object",
            "required": ["failure"],
            "additionalProperties": False,
            "properties": {
                "failure": {"type": "string"},
                "detail": {"type": "string"},
            },
        },
    },
    "oneOf": [{"required": ["result"]}, {"required": ["failed"]}],
}
