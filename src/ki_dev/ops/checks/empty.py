"""Leeres Laufdelta vor dem Vorlauf, ausschließlich lesend.

run_base ist ein Git-Commit oder die Git-/Beads-Referenzgrenze des
Laufs. Ohne Laufbasis verwendet manual
HEAD; ohne Git bleiben eigenständige Vorlaufprojekte unterstützt.
Für Beads-Deltas muss die Laufbasis die Dolt-Referenz mitbringen.
Rundenbasen sind hier absichtlich kein Vergleichsmaßstab.
"""

from collections.abc import Mapping
from pathlib import Path

from ki_dev.deltas.beads_changes import (
    build_beads_delta,
    capture_beads_ref,
    has_own_beads_dir,
)
from ki_dev.deltas.command import HOST_GIT, run_command
from ki_dev.deltas.contract import ChangeMedium, RefBoundary, VcsRef
from ki_dev.deltas.git_changes import build_worktree_git_delta
from ki_dev.deltas.ref_schema import ref_problems
from ki_dev.ops.checks.preflight import PreflightConfigError


def resolve_run_base(project_root: Path, run_base: object) -> object:
    """Fehlende Laufbasis erfassen, beim Laufstart vor dem Schreiben.

    Der Aufrufer gibt diese Basis im Ergebnis weiter, damit spätere
    Vorläufe auch nach einem Commit dieselbe Laufgrenze verwenden.
    """
    if run_base is not None:
        return run_base
    head = run_command([
        *HOST_GIT, "-C", str(project_root), "rev-parse", "HEAD",
    ])
    if head.exit_code:
        return None
    git_base = head.stdout.strip()
    if has_own_beads_dir(project_root):
        return {
            "git": git_base,
            "beads": capture_beads_ref(project_root).value,
        }
    return git_base


def run_delta_empty(project_root: Path, run_base: object) -> bool:
    """Delta gegen die bereits aufgelöste, unveränderte Laufbasis."""
    beads_base = None
    if run_base is None:
        return False
    if isinstance(run_base, str) and run_base:
        git_base = run_base
        # Ohne Dolt-Laufbasis ist keine Aussage über Beads möglich.
        if has_own_beads_dir(project_root):
            return False
    elif isinstance(run_base, Mapping):
        git_base = _ref(run_base, "git")
        beads_base = _ref(run_base, "beads")
    else:
        raise PreflightConfigError("run_base: Referenzgrenze erwartet")
    git = build_worktree_git_delta(
        project_root, VcsRef(ChangeMedium.GIT, git_base)
    )
    if not git.is_empty:
        return False
    if beads_base is None:
        return True
    beads = build_beads_delta(
        project_root,
        RefBoundary(
            VcsRef(ChangeMedium.BEADS, beads_base),
            capture_beads_ref(project_root),
        ),
    )
    return beads.is_empty


def _ref(run_base: Mapping, medium: str) -> str:
    value = run_base.get(medium)
    if problems := ref_problems(value, medium, f"run_base.{medium}"):
        raise PreflightConfigError("; ".join(problems))
    return value["value"] if isinstance(value, Mapping) else value
