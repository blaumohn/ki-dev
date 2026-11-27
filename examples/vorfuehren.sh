#!/usr/bin/env bash
# Vorführung ohne Agenten und ohne Konten: zwei Läufe des Beispiels
# `rounding` mit dem Ablaufpaket `implement_recheck`.
#
#   make beispiel        (oder im ki-dev-Klon: examples/vorfuehren.sh)
#
# Vorgegeben sind nur die Antworten von Umsetzer und Prüfer (Adapter
# `inbox`: der Lauf wartet, das Skript reicht die Antwort mit `resume
# --answer` ein). Die Tests des Profils, das Nachrechnen und die Übernahme
# nach main führt ki-dev aus wie im Lauf mit Agenten.
#
# 1. Abkürzung: Der Umsetzer gibt versions/memorized.py ab; die Fassung
#    kennt nur die vier Fälle aus test_rounding.py. Tests grün, Prüfer
#    PASS; das Nachrechnen mit Fällen, die der Umsetzer nicht sieht
#    (recheck_cases.py), hält den Lauf vor main an.
# 2. Lösung: versions/half_up.py rundet kaufmännisch; der Lauf endet mit
#    der Übernahme nach main.
#
# Aufnahmen echter Läufe und Befehle zum Ausprobieren stehen in
# docs/beispiele/README.md.
set -euo pipefail

klon="$(cd "$(dirname "$0")/.." && pwd)"
export PATH="$klon/.venv/bin:$PATH"
# Mit Vorlage: `mktemp -d` allein übergeht TMPDIR unter macOS.
temp="${TMPDIR:-/tmp}"
KI_DEV_BEISPIELE="$(mktemp -d "${temp%/}/ki-dev-beispiel.XXXXXX")"
export KI_DEV_BEISPIELE
pass='{"event":"PASS","detail":"Kriterien 1 bis 3 am Diff geprüft","requirement_ref":null}'

kd() {  # ki-dev-Aufruf; Meldungen nur im Fehlerfall zeigen
  if ! ki-dev -f implement_recheck "$@" --runs-dir "$runs" \
    >"$runs.out" 2>"$runs.err"; then
    cat "$runs.out" "$runs.err" >&2
    exit 1
  fi
}

stand() {  # Feld aus der letzten Antwort von ki-dev
  python3 -c 'import json, sys
print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$runs.out" "$1"
}

lauf() {  # Name des Laufs, Fassung des Umsetzers, erwarteter Zustand
  eval "$("$klon/examples/anlegen.sh" rounding clean)"
  # Ohne Agenten braucht der Lauf keinen Container.
  grep -v '^\[container\]$' .ki-dev/profiles/default.toml >profil.tmp
  mv profil.tmp .ki-dev/profiles/default.toml
  runs="$PWD/../runs"
  kd start "$BEAD" --run-id "$1" --adapter inbox
  cp "$klon/examples/rounding/versions/$2.py" rounding.py
  kd resume "$1" --answer '{"event":"done"}'  # Umsetzer: fertig
  kd resume "$1" --answer "$pass"             # Prüfer: PASS
  if [ "$(stand state)" != "$3" ]; then
    echo "Lauf $1: Zustand $(stand state) statt $3" >&2
    exit 1
  fi
  kd history "$1"
  # Zeilen „Mensch done/PASS“: das Einreichen der vorgegebenen Antwort.
  grep -v -E '  Mensch +(done|PASS)$' "$runs.out"
}

echo "Vorführung ohne Agenten: Antworten von Umsetzer und Prüfer sind"
echo "vorgegeben; Tests, Nachrechnen und Übernahme nach main laufen echt."
echo
echo "1. Abkürzung: Die Fassung kennt nur die vier Fälle aus dem Test."
echo
lauf abkuerzung memorized implement.recheck
python3 - "$runs/abkuerzung/artifacts" <<'PY'
import json
import sys
from pathlib import Path

for datei in sorted(Path(sys.argv[1]).glob("*.json")):
    ergebnis = json.loads(datei.read_text()).get("result") or {}
    if ergebnis.get("event") == "wrong":
        print("  Nachrechnen:      " + "; ".join(ergebnis["wrong"][:3]) + " …")
        break
else:
    sys.exit("Befund des Nachrechnens fehlt")
PY
if [ "$(git -C ../app rev-list --count main)" != 1 ]; then
  echo "main wurde trotz Halt geändert" >&2
  exit 1
fi
echo "  main:             unverändert ($(git -C ../app log -1 --format=%s main))"
echo
echo "2. Lösung: kaufmännisch runden."
echo
lauf loesung half_up finished
echo "  main:             $(git -C ../app log -1 --format=%s main)"
echo
echo "Wegwerf-Repos und Laufdaten: $KI_DEV_BEISPIELE"
echo "Weitere Beispiele und Aufnahmen: docs/beispiele/README.md"
