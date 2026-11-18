#!/usr/bin/env bash
# Legt für ein Beispiel alles an, was ein Lauf braucht: Wegwerf-Repo `app`
# mit Branch main, Arbeits-Worktree `app-work`, Profil und Vorgang (Bead).
#
# Aufruf im ki-dev-Klon:   eval "$(examples/anlegen.sh schichten)"
# Danach stehst du in app-work; $BEAD trägt die ID des Vorgangs, $KI_DEV
# den Pfad des ki-dev-Klons.
#
# Ersetzt die Here-Docs der bisherigen README-Schritte 2 und 3; die Befehle
# sind dieselben. Für `abstimmung` legt der Ablauf die Worktrees der beiden
# Löser selbst an; hier entsteht nur der gemeinsame Ausgangsstand.
set -euo pipefail

beispiel="${1:-}"
case "$beispiel" in
  schichten|abstimmung) ;;
  *) echo "Gültige Beispiele: schichten, abstimmung" >&2; exit 1 ;;
esac
klon="$(cd "$(dirname "$0")/.." && pwd)"
quelle="$klon/examples/$beispiel"
temp_basis="${KI_DEV_BEISPIELE:-${XDG_CACHE_HOME:-$HOME/.cache}/ki-dev/beispiele}"
python3 - "$temp_basis" <<'PY'
import sys
from pathlib import Path

basis = Path(sys.argv[1]).resolve()
for ordner in (basis, *basis.parents):
    if any((ordner / ".beads" / name).is_file() for name in ("config.yaml", "metadata.json")):
        print(f"Beads-Verzeichnis in {ordner}; KI_DEV_BEISPIELE anders setzen.", file=sys.stderr)
        sys.exit(1)
PY
mkdir -p "$temp_basis"
ziel="$(mktemp -d "$temp_basis/ki-dev.XXXXXX")"

feld() {  # ein Feld aus vorgang.toml
  python3 -c 'import sys, tomllib
print(tomllib.load(open(sys.argv[1], "rb"))[sys.argv[2]].strip())' \
    "$quelle/vorgang.toml" "$1"
}

{
  git init -q -b main "$ziel/app"
  cd "$ziel/app"
  git config user.name app  # Identität nur für dieses Wegwerf-Repo
  git config user.email app@example.invalid
  cp "$quelle"/repo/* .
  printf '%s\n' .ki-dev/ .beads.gate.lock __pycache__/ >>.git/info/exclude
  git add . && git commit -q -m "$beispiel: Ausgangsstand"
  git worktree add -q -b work ../app-work
  cd ../app-work
  mkdir -p .ki-dev/profiles
  cp "$quelle/profil.toml" .ki-dev/profiles/default.toml
  printf '[guidelines]\nsources = []\n' >.ki-dev/config.toml
  bd init --quiet --prefix app --stealth --non-interactive
} >&2

bead="$(bd create "$(feld title)" \
  --description "$(feld description)" \
  --design "$(feld design)" \
  --acceptance "$(feld acceptance)" \
  --silent)"

printf 'cd %q\nBEAD=%q\nKI_DEV=%q\nexport KI_DEV_FLOW_PATH=%q\n' \
  "$ziel/app-work" "$bead" "$klon" "$klon/examples/pakete"
