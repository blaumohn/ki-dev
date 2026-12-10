#!/usr/bin/env bash
# Legt für ein Beispiel alles an, was ein Lauf braucht: Wegwerf-Repo `app`
# mit Branch main, Arbeits-Worktree `app-work`, Profil und Vorgang (Bead).
#
# Aufruf im ki-dev-Klon:   eval "$(examples/anlegen.sh schichten)"
#                          eval "$(examples/anlegen.sh rounding clean)"
# Danach stehst du in app-work; $BEAD trägt die ID des Vorgangs, $KI_DEV
# den Pfad des ki-dev-Klons.
#
# Ersetzt die Here-Docs der bisherigen README-Schritte 2 und 3; die Befehle
# sind dieselben. Für `abstimmung` legt der Ablauf die Worktrees der beiden
# Löser selbst an; hier entsteht nur der gemeinsame Ausgangsstand.
set -euo pipefail

beispiel="${1:-}"
case "$beispiel" in
  schichten|abstimmung|rounding) ;;
  *) echo "Gültige Beispiele: schichten, abstimmung, rounding" >&2; exit 1 ;;
esac
klon="$(cd "$(dirname "$0")/.." && pwd)"
quelle="$klon/examples/$beispiel"
profil="$quelle/profil.toml"
vorgang="$quelle/vorgang.toml"
if [ "$beispiel" = rounding ]; then  # rounding: Vorgang als zweites Argument
  case "${2:-}" in
    clean|contradiction) ;;
    *) echo "Gültige Vorgänge für rounding: clean, contradiction" >&2; exit 1 ;;
  esac
  profil="$quelle/profile.toml"
  vorgang="$quelle/tasks/$2.toml"
fi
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

feld() {  # ein Feld des Vorgangs
  python3 -c 'import sys, tomllib
print(tomllib.load(open(sys.argv[1], "rb"))[sys.argv[2]].strip())' \
    "$vorgang" "$1"
}

{
  git init -q -b main "$ziel/app"
  cd "$ziel/app"
  git config user.name app  # Identität nur für dieses Wegwerf-Repo
  git config user.email app@example.invalid
  cp "$quelle"/repo/* .
  if [ "$beispiel" = rounding ]; then
    feld test >test_rounding.py  # die Testdatei bringt der Vorgang mit
    cp "$quelle/recheck_cases.py" ../
  fi
  printf '%s\n' .ki-dev/ .beads.gate.lock __pycache__/ >>.git/info/exclude
  git add . && git commit -q -m "$beispiel: Ausgangsstand"
  mkdir -m 700 .beads
  # bd init an die lokale Konfiguration binden; sie trägt nur den lint-Block
  # (Längengrenzen der Bead-Felder) und den Schalter max-chars unter
  # validation: (Ablehnung zu langer Felder) aus der Konfiguration des Klons
  awk '/^lint:/{p=1;print;next} p&&/^[^[:space:]#]/{p=0} p' \
    "$klon/.beads/config.yaml" >.beads/config.yaml
  if [ ! -s .beads/config.yaml ]; then
    echo "Kein lint:-Block in $klon/.beads/config.yaml." >&2
    exit 1
  fi
  schalter="$(awk '/^validation:/{p=1;next} p&&/^[^[:space:]#]/{p=0}
    p&&/^[[:space:]]+max-chars:/' "$klon/.beads/config.yaml")"
  if [ -z "$schalter" ]; then
    echo "Kein Eintrag max-chars unter validation: in $klon/.beads/config.yaml." >&2
    exit 1
  fi
  printf 'validation:\n%s\n' "$schalter" >>.beads/config.yaml
  BEADS_DIR="$PWD/.beads" BEADS_DB= BD_DB= \
    bd init --quiet --prefix app --stealth --non-interactive
  git worktree add -q -b work ../app-work
  cd ../app-work
  mkdir -p .ki-dev/profiles
  cp "$profil" .ki-dev/profiles/default.toml
  printf '[guidelines]\nsources = []\n' >.ki-dev/config.toml
} >&2

bead="$(BEADS_DIR="$PWD/../app/.beads" BEADS_DB= BD_DB= bd create "$(feld title)" \
  --description "$(feld description)" \
  --design "$(feld design)" \
  --acceptance "$(feld acceptance)" \
  --silent)"

printf 'cd %q\nBEAD=%q\nKI_DEV=%q\nexport KI_DEV_FLOW_PATH=%q\n' \
  "$ziel/app-work" "$bead" "$klon" \
  "$klon/workflows/schichten:$klon/workflows/implement_recheck"
