"""Prüfbefehl im Container ausführen."""

from __future__ import annotations

from pathlib import Path

from ki_dev.adapter.executors import TurnStatus
from ki_dev.ops.checks.preflight import CommandSpec
from ki_dev.ops.checks.preflight_config import CommandResult
from ki_dev.ops.checks.preflight_output import _exit_detail


def container_check(
    process, root: Path, spec: CommandSpec,
) -> CommandResult:
    """Container-Ergebnis in den Vorlaufbericht übersetzen."""
    result = process(
        list(spec.argv), stdin="", cwd=root, timeout_s=spec.timeout_s,
    )
    code = result.exit_code
    detail = _exit_detail(
        code if code is not None else -1,
        result.stdout + result.stderr + (result.error or ""),
    )
    return CommandResult(
        spec.name, spec.argv,
        "pass" if result.status is TurnStatus.OK else "fail",
        code, detail, omitted=False, added=spec.added,
    )
