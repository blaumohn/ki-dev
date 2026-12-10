#!/usr/bin/env bash
# Offline-Vorführung von `ki-dev -f implement`: Umsetzung mit Mock-Adaptern.
#
# Legt in einem Wegwerfverzeichnis ein Git-Repo (Ziel-Worktree `main`,
# Arbeits-Worktree `arbeit`) mit Beads-Projekt und Profil an und fährt
# einen Lauf für einen Bead:
# Schreiben → Test-Tor → Review fix → Schreiben → Test-Tor → Review PASS
# → geprüfte Übernahme nach main.
# Kein Anbieterzugang nötig; braucht git, bd und das Projekt-venv.
#
#   scripts/demo-mock-lauf.sh [VERZEICHNIS]
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# CLI und Ablauf gehören zum Checkout, auch bei älterem installiertem Paket.
export PYTHONPATH="$ROOT/src"
# Der mitgelieferte Ablauf implement, kein Paket aus dem Suchpfad.
unset KI_DEV_FLOW_PATH
KI_DEV="${KI_DEV:-$ROOT/.venv/bin/ki-dev}"
KI_DEV_PYTHON="${KI_DEV_PYTHON:-$ROOT/.venv/bin/python}"
DEMO="${1:-$(mktemp -d)/ki-dev-demo}"
export GIT_AUTHOR_NAME=demo GIT_AUTHOR_EMAIL=demo@example.invalid
export GIT_COMMITTER_NAME=demo GIT_COMMITTER_EMAIL=demo@example.invalid

mkdir -p "$DEMO"
git init -q -b main "$DEMO/ziel"
printf '.beads.gate.lock\n' >"$DEMO/ziel/.gitignore"
mkdir -p "$DEMO/ziel/.ki-dev"
printf '[guidelines]\nsources = []\n' >"$DEMO/ziel/.ki-dev/config.toml"
git -C "$DEMO/ziel" add .gitignore .ki-dev/config.toml
git -C "$DEMO/ziel" commit -q -m start
git -C "$DEMO/ziel" worktree add -q -b arbeit "$DEMO/arbeit"
echo "[demo] Beads initialisieren: $DEMO/arbeit" >&2
(cd "$DEMO/arbeit" && bd init --quiet --prefix demo --skip-agents --skip-hooks \
  --stealth --non-interactive &&
  for feld in description design acceptance_criteria notes; do
    bd config set "lint.max-chars.$feld" 4000 >/dev/null
  done &&
  bd config set validation.max-chars error >/dev/null)

echo "[demo] Bead erstellen" >&2
BEAD="$(cd "$DEMO/arbeit" && bd create "MOCK.md je Runde ergänzen" \
  --description "MOCK.md um eine Zeile je Runde ergänzen" \
  --design "Mock-Adapter schreiben die Zeile" \
  --acceptance "1. MOCK.md existiert
2. [error] entfällt: der Mock schreibt nur eine Zeile" --silent)"

# Antworten des Prüfers: erst ein Befund zu Kriterium 1, dann PASS.
antworten='"answers":{"invalid_input":"nichts gefunden","fake_only":"nichts gefunden","out_of_scope":"nichts gefunden"},"observations":[]'
cat >"$DEMO/profil.toml" <<EOF
workdir = "$DEMO/arbeit"
access_profile = "write"

[finalization]
target_workdir = "$DEMO/ziel"
target_ref = "refs/heads/main"
commit_message = "Geprüfter Abschluss (Demo)"

[[tests]]                       # Tor: die Datei des Auftrags ist da
name = "mock-datei"
argv = ["test", "-s", "MOCK.md"]
base_check = false              # die Datei entsteht erst im Lauf

[worker]
executor = "mock"
file = "MOCK.md"
answers = ['{}', '{}']

[review]
executor = "mock"
answers = [
  '{"event":"fix","detail":"vorgegebene Antwort","requirement_ref":"AC1",$antworten}',
  '{"event":"PASS","detail":"","requirement_ref":null,$antworten}',
]
EOF

echo "[demo] Mock-Lauf starten: $BEAD" >&2
if (cd "$DEMO/arbeit" && "$KI_DEV" -f implement start "$BEAD" \
  --profile "$DEMO/profil.toml" --run-id demo --runs-dir "$DEMO/runs" \
  >"$DEMO/result.json"); then
  :
else
  demo_status=$?
  cat "$DEMO/result.json" >&2
  exit "$demo_status"
fi
"$KI_DEV_PYTHON" - "$DEMO/result.json" <<'PY'
import json
import sys

result = json.loads(open(sys.argv[1], encoding="utf-8").read())
if result["status"] != "finished":
    sys.exit(str(result.get("reason") or "Demo nicht abgeschlossen"))
PY
echo "Demo-Verlauf (Platzhalter-Agenten mit vorgegebenen Antworten):"
(cd "$DEMO/arbeit" && "$KI_DEV" -f implement history demo \
  --runs-dir "$DEMO/runs")
echo "Datei auf main: ziel/MOCK.md"
sed 's/^/  /' "$DEMO/ziel/MOCK.md"
echo "Laufverzeichnis: $DEMO/runs/demo"
