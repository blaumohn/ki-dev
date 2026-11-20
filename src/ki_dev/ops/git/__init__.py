"""Git-Abschlussoperationen mit explizit gebundenen Eingaben."""

from collections.abc import Mapping
from functools import partial
from pathlib import Path

from ki_dev.flow.binding import OperationSpec
from ki_dev.ops.git.finalizer import Finalizer


def catalog(finalizer: Finalizer) -> dict[str, OperationSpec]:
    """Dienste injizieren; Laufdaten liefert die Bindung des Ablaufs."""
    return {
        "git.freeze": OperationSpec(
            partial(_freeze, finalizer),
            {"type": "array", "minItems": 3, "maxItems": 3},
            {"type": "object"},
        ),
        "git.finalize_history": OperationSpec(
            finalizer.finalize_history,
            {"type": "array", "minItems": 1, "maxItems": 1},
            {"type": "object"},
        ),
        "git.verify": OperationSpec(
            finalizer.verify,
            {"type": "array", "minItems": 2, "maxItems": 2},
            {"type": "object"},
            partial(_event, "final_ok", "final_mismatch"),
        ),
        "git.integrate": OperationSpec(
            finalizer.integrate,
            {"type": "array", "minItems": 2, "maxItems": 2},
            {"type": "object"},
            partial(_event, "integrated", "integration_failed"),
        ),
        "git.rebase": OperationSpec(
            finalizer.rebase,
            {"type": "array", "minItems": 2, "maxItems": 2},
            {"type": "object", "required": ["event", "run_base"]},
        ),
    }


def _freeze(finalizer, task, run_base, reviewed_refs) -> dict:
    source = (
        task["workdir"] if isinstance(task, Mapping) else task.workdir
    )
    run_id = (
        task["run_id"] if isinstance(task, Mapping) else task.run_id
    )
    return finalizer.freeze(
        source=Path(source),
        run_id=run_id,
        base_refs=run_base,
        reviewed_refs=reviewed_refs,
        beads_read_set=(
            task.get("beads_read_set") if isinstance(task, Mapping)
            else getattr(task, "beads_read_set", None)
        ),
    )


def _event(success: str, failure: str, result: dict) -> dict:
    return {**result, "event": success if result["ok"] else failure}
