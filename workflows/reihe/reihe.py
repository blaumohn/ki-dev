"""Beispielpaket für einen Auftrag an mehrere Eingabedateien."""

from ki_dev.flow_ops.reihe import PLUG as PLUG
from ki_dev.flow_ops.reihe import sample as sample
from ki_dev.flow_ops.reihe import take as take


def check_name(ctx):
    answer = ctx.inputs["answer"]
    name = answer.get("name") if isinstance(answer, dict) else None
    if isinstance(name, str) and name.strip():
        return "passed"
    return {
        "event": "rejected",
        "meldung": "Das Feld name braucht einen Text.",
    }
