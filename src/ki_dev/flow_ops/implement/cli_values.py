"""Geprüfte Profilwerte in Laufzeitwerte übersetzen."""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from typing import cast

from ki_dev.flow_ops.implement.config import RunConfigError
from ki_dev.flow_ops.implement.machine import Limits
from ki_dev.repository_evidence import CheckCommand
from ki_dev.review_context import ProjectionLimits
from ki_dev.runner.safety import SafetyLimits


def _safety(value: object) -> SafetyLimits:
    try:
        return SafetyLimits(**_mapping(value, "safety_limits"))
    except (TypeError, ValueError) as exc:
        raise RunConfigError(str(exc)) from exc



def _check(value: object) -> CheckCommand:
    item = cast(dict[str, object], value)
    argv = cast(list[str], item["argv"])
    timeout = cast(float, item.get("timeout_s", 600.0))
    try:
        return CheckCommand(
            _text(item, "name"), tuple(argv), float(timeout)
        )
    except ValueError as exc:
        raise RunConfigError(str(exc)) from exc



def _limits(value: object) -> Limits:
    fields = asdict(Limits())
    fields.update(_mapping(value, "limits"))
    try:
        return Limits(**fields)
    except (TypeError, ValueError) as exc:
        raise RunConfigError(str(exc)) from exc



def _projection(value: object) -> ProjectionLimits:
    fields = asdict(ProjectionLimits())
    fields.update(_mapping(value, "projection_limits"))
    try:
        return ProjectionLimits(**fields)
    except (TypeError, ValueError) as exc:
        raise RunConfigError(str(exc)) from exc



def _load_json(path: Path) -> object:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RunConfigError(
            f"Konfiguration nicht lesbar: {exc}"
        ) from exc
    return value



def _required_object(
    value: dict[str, object], name: str
) -> dict[str, object]:
    item = value.get(name)
    if not isinstance(item, dict):
        raise RunConfigError(f"{name} muss ein Objekt sein")
    return cast(dict[str, object], item)



def _mapping(value: object, name: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise RunConfigError(f"{name} muss ein Objekt sein")
    return cast(dict[str, object], value)



def _list(value: dict[str, object], name: str) -> list[object]:
    item = value.get(name, [])
    if not isinstance(item, list):
        raise RunConfigError(f"{name} muss eine Liste sein")
    return item



def _text(value: dict[str, object], name: str) -> str:
    item = value.get(name)
    if not isinstance(item, str) or not item.strip():
        raise RunConfigError(f"{name} muss nichtleerer Text sein")
    return item



