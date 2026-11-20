"""Paket rounding: recheck rechnet Fälle nach, die weder Test noch Vorgang
nennen; bei allen runden kaufmännisch und zur geraden Zahl gleich."""

import runpy

CASES = {0: 0, 49: 0, 51: 100, 99: 100, 350: 400, 1049: 1000, 1051: 1100}


def recheck(ctx):
    found = runpy.run_path(str(ctx.workdir / "rounding.py"))["round_to_euro"]
    wrong = [f"{cent} → {found(cent)}, erwartet {euro}"
             for cent, euro in CASES.items() if found(cent) != euro]
    return {"event": "wrong" if wrong else "ok", "wrong": wrong}
