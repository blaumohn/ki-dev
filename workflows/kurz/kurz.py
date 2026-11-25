"""Paket kurz: eine eigene Operation zählt die Zeilen von notiz.txt."""

from ki_dev.ops.context.blocks import BLOCKS, FIELDS
from ki_dev.runner.turns import Plug


def count_lines(ctx):
    text = (ctx.workdir / "notiz.txt").read_text(encoding="utf-8")
    return {"event": "counted", "lines": len(text.splitlines())}


def _lines(turn):
    return turn.data["lines"]


PLUG = Plug({**FIELDS, "lines": _lines}, BLOCKS)
