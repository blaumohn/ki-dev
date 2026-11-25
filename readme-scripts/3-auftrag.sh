# Im selben Terminal wie die Einrichtung. Die Befehle legen zuerst das
# Repo an, an dem gearbeitet wird, ein Wegwerf-Repo mit Code und Tests:
# `app` trägt den Zielbranch `main`, im Worktree `app-work` arbeiten die
# Agenten. Danach speichert `bd create` die Eingabe des Laufs: den
# Auftrag mit Problem, Entwurf und Abnahmekriterien.
#
# ```bash
KI_DEV="$PWD"  # ki-dev-Klon; Schritt 7 holt daraus seine Dateien
cd "$(mktemp -d "${TMPDIR:-/tmp}/ki-dev.XXXXXX")"
git init -q -b main app && cd app  # Wegwerf-Repo
git config user.name app  # Identität nur für dieses Wegwerf-Repo
git config user.email app@example.invalid
cat >version.py <<'EOF'
def is_newer(a, b):
    return a > b
EOF
cat >tests.py <<'EOF'
from version import is_newer

assert is_newer("2.0.0", "1.9.9")
assert not is_newer("1.10.0", "1.9.0")
EOF
printf '%s\n' .ki-dev/ .beads.gate.lock __pycache__/ \
  >>.git/info/exclude  # Profile, Python-Cache
git add . && git commit -q -m "is_newer()" &&
mkdir -m 700 .beads &&
printf '{}\n' >.beads/config.yaml &&  # bd init an die lokale Konfiguration binden
BEADS_DIR="$PWD/.beads" BEADS_DB= BD_DB= \
  bd init --quiet --prefix app --stealth --non-interactive &&
python3 - "$KI_DEV/.beads/config.yaml" <<'PY' &&
import sys
from pathlib import Path

import yaml

source = yaml.safe_load(Path(sys.argv[1]).read_text(encoding="utf-8"))
target = Path(".beads/config.yaml")
config = yaml.safe_load(target.read_text(encoding="utf-8"))
for key in ("max-chars", "max-chars-hint"):
    config.setdefault("lint", {})[key] = source["lint"][key]
target.write_text(yaml.safe_dump(config, allow_unicode=True), encoding="utf-8")
PY
git worktree add -q -b work ../app-work &&  # Arbeits-Worktree der Agenten
cd ../app-work &&
BEAD="$(BEADS_DIR="$PWD/../app/.beads" BEADS_DB= BD_DB= \
  bd create "is_newer() compares versions as text" \
  --description "is_newer('1.10.0', '1.9.0') returns False" \
  --design "fix version.py" \
  --acceptance "1. is_newer('1.10.0', '1.9.0') is True
2. tests.py stays unchanged
3. [error] not applicable: versions here are always well-formed" \
  --silent)" &&
echo "$BEAD"
# ```
#
# `$BEAD` ist die ID des Auftrags, etwa `app-7k2`.
#
# - **Der Widerspruch:** Kriterium 1 verlangt den Zahlenvergleich; die
#   zweite Zeile von `tests.py` prüft noch den Textvergleich, und
#   Kriterium 2 verbietet, sie zu ändern. Diesen Widerspruch löst nur
#   ein Mensch; darauf ist das [Beispiel](docs/beispiele/halt-bei-widerspruch.de.md#überblick) angelegt.
# - **Form der Kriterien:** Sie sind nummeriert, und eines nennt mit
#   `[error]` den Fehlerfall oder wie hier, warum keiner anfällt; sonst
#   startet der Lauf nicht.
# - **Zweiter Auftrag:** Den lösbaren
#   legt [Schritt 7](#7-zweiter-auftrag-lösbar) an.
