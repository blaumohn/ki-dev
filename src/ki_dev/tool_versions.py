"""Gemeinsame Versionsquelle fuer Image-Build und Python-Paket."""

from __future__ import annotations

import json
import sys
from hashlib import sha256
from importlib.resources import files
from pathlib import Path

from jsonschema import Draft202012Validator

from ki_dev.config_sources import ConfigSource

_FILE_NAME = "tool-versions.json"
CONFIG_SOURCE = ConfigSource(
    "Lauf (Agenten-CLI-Versionen)",
    f"ki_dev/{_FILE_NAME} (Paket)",
    path=Path(str(files("ki_dev").joinpath(_FILE_NAME))),
)

_VERSION_KEYS = (
    "BD_VERSION",
    "CODEX_VERSION",
    "CLAUDE_VERSION",
    "DOLT_VERSION",
    "RUST_VERSION",
    "RUSTUP_VERSION",
    "GO_VERSION",
    "GOLANGCI_LINT_VERSION",
)
# Guenstigstes Modell je Agenten-CLI zur gepinnten CLI-Version (Profil
# des README-Beispiels, Effort ``low``); keine Build-Argumente.
_MODEL_KEYS = ("CODEX_LOW_COST_MODEL", "CLAUDE_LOW_COST_MODEL")
_PROPERTIES = {
    "BD_COMMIT": {"type": "string", "pattern": r"^[a-f0-9]{40}$"},
    "BD_REPOSITORY": {
        "type": "string",
        "pattern": r"^https://github\.com/[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+$",
    },
    **dict.fromkeys(
        _VERSION_KEYS,
        {"type": "string", "pattern": r"^[0-9]+\.[0-9]+\.[0-9]+$"},
    ),
    **dict.fromkeys(
        ("NODE_IMAGE", "PYTHON_IMAGE"),
        {
            "type": "string",
            "pattern": r"^[a-z0-9/.-]+:[a-zA-Z0-9_.-]+$",
        },
    ),
    **dict.fromkeys(
        ("GO_SHA256_AMD64", "GO_SHA256_ARM64"),
        {"type": "string", "pattern": r"^[a-f0-9]{64}$"},
    ),
    **dict.fromkeys(
        _MODEL_KEYS,
        {"type": "string", "pattern": r"^[a-z0-9][a-z0-9.-]*$"},
    ),
}
_VALIDATOR = Draft202012Validator(
    {
        "type": "object",
        "properties": _PROPERTIES,
        "required": list(_PROPERTIES),
        "additionalProperties": False,
    }
)


def load_tool_versions() -> dict[str, str]:
    resource = files("ki_dev").joinpath(_FILE_NAME)
    try:
        values = json.loads(resource.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeError) as exc:
        raise ValueError(
            "tool-versions.json: ungueltiges JSON"
        ) from exc
    validate_tool_versions(values)
    return values


def validate_tool_versions(values: object) -> None:
    for error in _VALIDATOR.iter_errors(values):
        path = ".".join(map(str, error.absolute_path)) or "$"
        raise ValueError(
            f"tool-versions.json: {path}: {error.validator}"
        )


def build_args() -> dict[str, str]:
    """Image-Build-Pins ohne Modellkonfiguration."""
    return select_build_args(load_tool_versions())


def select_build_args(values: dict[str, str]) -> dict[str, str]:
    """Build-Args aus geprüften Versionswerten, ohne Modellschlüssel."""
    return {
        key: value
        for key, value in values.items()
        if key not in _MODEL_KEYS
    }


def image_tag() -> str:
    pins = json.dumps(
        build_args(), sort_keys=True, separators=(",", ":")
    )
    return f"ki-dev-agent:v-{sha256(pins.encode('utf-8')).hexdigest()}"


if __name__ == "__main__":
    if sys.argv[1:] == ["image-tag"]:
        print(image_tag())
    elif not sys.argv[1:]:
        for key, value in build_args().items():
            print("--build-arg")
            print(f"{key}={value}")
    else:
        sys.exit("Aufruf: python -m ki_dev.tool_versions [image-tag]")
