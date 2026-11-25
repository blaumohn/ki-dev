"""Felder einer Rolle im Profil, je Transport ihres Executors."""

from __future__ import annotations

from ki_dev.adapter import manual, mock
from ki_dev.adapter.executors import (
    Effort,
    ExecutorSpec,
    cli_transports,
    openai_http,
)
from ki_dev.runner.limits import ROLE_SCHEMA
from ki_dev.runner.profile_params import ProfileError

TEXT = {"type": "string", "pattern": r"\S"}
POSITIVE = {"type": "number", "exclusiveMinimum": 0}
OPENAI_HTTP_FIELDS = {
    "base_url": {"type": "string", "pattern": r"^https?://\S+$"},
    "model": TEXT,
    "max_tokens": {"type": "integer", "minimum": 1},
    "temperature": {"type": "number", "minimum": 0},
}


def role_schema(specs: dict) -> dict:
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
        "timeout_s": POSITIVE,
    }
    required = []
    if spec.transport in cli_transports():
        required = ["model", "effort"]
        properties.update({
            "session_id": TEXT,
            "model": TEXT,
            "effort": {"enum": [item.value for item in Effort]},
            "executable": TEXT,
        })
    elif spec.transport == openai_http.NAME:
        required = ["base_url", "model"]
        properties.update(OPENAI_HTTP_FIELDS)
    elif spec.transport == mock.NAME:
        properties["answers"] = {
            "type": "array", "items": {"type": "string"}
        }
        properties["file"] = TEXT
    elif spec.transport not in (manual.CONSOLE, manual.INBOX):
        raise ProfileError(f"executor.{spec.name}: transport")
    return {
        "additionalProperties": False,
        "required": required,
        "properties": properties,
    }
