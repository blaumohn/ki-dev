#!/usr/bin/env bash
# Test für readme-scripts/8-demo.sh, gestartet im ki-dev-Klon nach der
# Einrichtung: make demo. Der Demo-Lauf endet mit status finished nach
# zwei Runden; MOCK.md liegt auf main. Den Auszug leitet der Test aus der
# geprüften Ereignisfolge in events.jsonl ab, nicht aus dem Ausgabetext.
# Wird die Datei per source geladen, startet main nicht; dann ist
# record_demo_result LOG einzeln aufrufbar.
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

main() {
  readme_run 8-demo.sh
  record_demo_result "$README_LOG"
}

# Auszug aus dem Demo-Log LOG; Ergebnis passed nur mit gültigem Auszug.
record_demo_result() {
  demo_excerpt "$1" >"$1.auszug" || return
  readme_result passed "$1.auszug"
}

# Prüft den Lauf an seinen Artefakten (result.json, events.jsonl,
# MOCK.md auf main), damit ein fest ausgegebener Erfolgstext nicht
# genügt, und gibt den Auszug aus.
demo_excerpt() {
  python3 - "$1" <<'PY'
import json
import re
import subprocess
import sys
from pathlib import Path

# Stationen des Ablaufs (region "ablauf") in Dateireihenfolge, ohne
# Haltepunkte und die Schritte der Übernahme vor integrated.
EXPECTED = [
    ("implement", "done"),
    ("implement.preflight", "checks_passed"),
    ("implement.review", "fix"),
    ("implement.correction", "done"),
    ("implement.preflight", "checks_passed"),
    ("implement.review", "PASS"),
    ("implement.integrate", "integrated"),
]
NOT_STATIONS = {"hold", "frozen", "history_finalized", "final_ok"}
# Zeile je Station; eine Runde endet mit der Prüfung.
LABELS = {
    "implement": "Umsetzung  abgegeben",
    "implement.correction": "Umsetzung  Korrektur abgegeben",
    "implement.preflight": "Tests      bestanden",
    "implement.review": "Prüfung    {}",
}
VERDICTS = {"fix": "Korrektur verlangt", "PASS": "angenommen"}
RESULT = "ziel/MOCK.md"


def main(log: Path) -> None:
    run = run_dir(log.read_text(encoding="utf-8"))
    demo = run.parent.parent
    check_finished(demo)
    stations = checked_stations(run)
    check_result_file(demo)
    print("\n".join(excerpt(stations)))


def run_dir(text: str) -> Path:
    match = re.search(r"^Laufverzeichnis: (.+)$", text, re.MULTILINE)
    if match is None:
        sys.exit("Demo-Laufverzeichnis fehlt in der Ausgabe")
    return Path(match[1])


def check_finished(demo: Path) -> None:
    result = json.loads((demo / "result.json").read_text())
    if result.get("status") != "finished":
        sys.exit(f"Demo-Endzustand {result!r} statt status finished")


def checked_stations(run: Path) -> list[tuple[str, str]]:
    lines = (run / "events.jsonl").read_text().splitlines()
    events = [json.loads(line) for line in lines if line.strip()]
    stations = [
        (e["state"], e["event"]) for e in events
        if e.get("region") == "ablauf" and e["event"] not in NOT_STATIONS
    ]
    if stations != EXPECTED:
        sys.exit(
            "Ereignisfolge des Demo-Laufs weicht ab: "
            f"{_pairs(stations)} statt {_pairs(EXPECTED)}"
        )
    return stations


def _pairs(stations: list[tuple[str, str]]) -> str:
    return ", ".join(f"{state}/{event}" for state, event in stations)


def check_result_file(demo: Path) -> None:
    path = demo / RESULT
    if not path.is_file():
        sys.exit(f"{RESULT} fehlt im Demo-Verzeichnis")
    lines = path.read_text().splitlines()
    if len(lines) != 2:
        sys.exit(f"{RESULT} hat {len(lines)} Zeilen statt eine je Runde")
    committed = subprocess.run(
        ["git", "-C", str(demo / "ziel"), "show", "main:MOCK.md"],
        capture_output=True, text=True, check=False,
    )
    if committed.returncode != 0 or committed.stdout.splitlines() != lines:
        sys.exit(f"{RESULT} weicht vom Stand auf main ab")


def excerpt(stations: list[tuple[str, str]]) -> list[str]:
    lines = ["Demo-Lauf mit vorgegebenen Antworten:"]
    round_number = 1
    for state, event in stations:
        if event == "integrated":
            lines.append(f"Übernahme  {RESULT} auf main")
            continue
        label = LABELS[state].format(VERDICTS.get(event))
        lines.append(f"Runde {round_number}  {label}")
        if event in VERDICTS:
            round_number += 1
    return lines


main(Path(sys.argv[1]))
PY
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
  main "$@"
fi
