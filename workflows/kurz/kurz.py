"""Paket kurz: eine eigene Operation zählt die Zeilen von notiz.txt."""


def count_lines(ctx):
    text = (ctx.workdir / "notiz.txt").read_text(encoding="utf-8")
    return {"event": "counted", "lines": len(text.splitlines())}
