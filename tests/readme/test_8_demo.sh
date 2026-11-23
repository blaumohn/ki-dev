#!/usr/bin/env bash
# Test für readme-scripts/8-demo.sh, gestartet im
# ki-dev-Klon nach der Einrichtung: make demo; der Demo-Lauf endet
# mit status finished nach zwei Runden. Auszug: Ablauf und Ergebnisdatei.
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

main() {
  local excerpt
  readme_run 8-demo.sh
  excerpt="$README_LOG.auszug"
  demo_excerpt "$README_LOG" >"$excerpt"
  readme_result passed "$excerpt"
}

# Demo-Ausgabe aus dem Log; den Erfolg zusätzlich an den Artefakten
# prüfen, damit ein fest ausgegebener Erfolgs-Text nicht genügt.
demo_excerpt() {
  python3 - "$1" "$(dirname "${BASH_SOURCE[0]}")" <<'PY'
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[2])
from history_excerpt import fit, rows

text = open(sys.argv[1], encoding="utf-8").read()
match = re.search(r"^Laufverzeichnis: (.+)$", text, re.MULTILINE)
if match is None:
    sys.exit("Demo-Laufverzeichnis fehlt in der Ausgabe")
run = Path(match[1])
demo = run.parent.parent
result = json.loads((demo / "result.json").read_text())
if result.get("status") != "finished":
    sys.exit(f"Demo-Endzustand {result!r} statt status finished")
events = [json.loads(line) for line in (run / "events.jsonl").read_text().splitlines()]
rounds = [e for e in events if e["region"] == "ablauf" and e["event"] == "done"]
if len(rounds) != 2:
    sys.exit(f"{len(rounds)} Runden statt 2")
reviews = [e["event"] for e in events if e["region"] == "ablauf"
           and e["event"] in {"fix", "PASS"}]
if reviews != ["fix", "PASS"]:
    sys.exit(f"Review-Folge {reviews!r} statt fix, PASS")
lines = (demo / "ziel/MOCK.md").read_text().splitlines()
if len(lines) != 2 or not all(line.startswith("Runde ") for line in lines):
    sys.exit("Ergebnis beider Runden fehlt auf main")
committed = subprocess.check_output(
    ["git", "-C", str(demo / "ziel"), "show", "main:MOCK.md"], text=True
)
if committed.splitlines() != lines:
    sys.exit("Ergebnis beider Runden fehlt im Ziel-Commit")
start = text.find(
    "Demo-Verlauf (Platzhalter-Agenten mit vorgegebenen Antworten):\n"
)
if start < 0:
    sys.exit("Erklärender Demo-Verlauf fehlt")
excerpt = [
    line for line in text[start:match.start()].rstrip().splitlines()
    if not line.startswith("Ablauf: ")  # Pfad des Ablaufs, stderr
]
# Verlauf (ab Zeile 2) auf den Auszug kürzen: so viele Antworten auf
# Prüffragen, wie neben Kopf- und Ergebniszeilen in 20 Zeilen passen.
history = rows(excerpt, 1)
tail = excerpt[1 + len(history):]
excerpt = excerpt[:1] + fit(history, 20 - 1 - len(tail)) + tail
for expected in ("Runde 1  Review    fix", "Runde 2  Review    PASS",
                 "Abschluss"):
    if not any(expected in line for line in excerpt):
        sys.exit(f"Demo-Verlauf ohne: {expected}")
print("\n".join(excerpt))
PY
}

main "$@"
