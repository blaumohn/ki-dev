"""Fehlerklassen, die der CLI-Einstieg als Exitcode meldet."""

from __future__ import annotations

from ki_dev.deltas import DeltaCommandError
from ki_dev.flow.binding import BindingError
from ki_dev.flow.model import FlowError
from ki_dev.handoff_limit import (
    GuidelineBlockTooLongError,
    HandoffBaseTooLongError,
)
from ki_dev.ops.checks.preflight_config import PreflightConfigError
from ki_dev.ops.context.bead_input import BeadInputInvalidError
from ki_dev.ops.context.beads_reader import BeadsReadError
from ki_dev.ops.git.support import FinalizationFailure
from ki_dev.run_store import RunStoreError

ERRORS = (
    ValueError,
    OSError,
    BeadsReadError,
    BeadInputInvalidError,
    FlowError,
    RunStoreError,
    BindingError,
    FinalizationFailure,
    DeltaCommandError,
)
"""Ein Befehl bricht mit Meldung und Exit 2 ab."""

REJECTED_INPUT = (
    BeadInputInvalidError,
    PreflightConfigError,
    GuidelineBlockTooLongError,
    HandoffBaseTooLongError,
)
"""Beim Rendern einer Übergabe abgelehnt: Der Lauf hält an, Exit 2.

Dazu gehören beide Größengrenzen: die der Basis
(``NAME.toml: handoff.base_max_chars`` des Ablaufs, ohne sie
``tool.ki-dev.handoff.base_max_chars``) und die des Leitlinienblocks
(``[guidelines] max_chars``).
"""
