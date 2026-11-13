"""Git-Katalog für Ablauf-Tests ohne Repository-Finalisierung."""

from dataclasses import replace

from ki_dev.ops.git import catalog
from ki_dev.ops.git.finalizer import StaticFinalizer


def finalization_catalog():
    specs = catalog(StaticFinalizer())
    specs["git.freeze"] = replace(
        specs["git.freeze"],
        input_defaults={
            "task": lambda: {"workdir": "/source", "run_id": "test"},
            "run_base": dict,
            "reviewed_refs": dict,
        },
    )
    return specs
