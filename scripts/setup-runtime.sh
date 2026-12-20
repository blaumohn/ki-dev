#!/usr/bin/env bash
# Baut jede Runtime als eigene Version neben die vorhandenen und schaltet
# erst nach erfolgreichem Bau über den Verweis current um. Laufende
# Prozesse behalten venv und Launcher ihrer Version. Vor dem Umschalten
# entfernt ki_dev.runtime_cleanup alte Versionen, die weder aktiv noch von
# einem Prozess oder offenen Lauf gebraucht sind; scheitert sie, wird die
# neue Version trotzdem aktiv und das Skript endet mit Exit 1.
set -euo pipefail

repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
data="${XDG_DATA_HOME:-$HOME/.local/share}/ki-dev"
link="$HOME/.local/bin/ki-dev"
entry="$data/current/venv/bin/ki-dev"
legacy_entry="$data/venv/bin/ki-dev"
python=${KI_DEV_SETUP_PYTHON:-python3}

fail() { printf '%s\n' "$*" >&2; exit 1; }

# shellcheck source=lib/build-lock.sh
source "$repo/scripts/lib/build-lock.sh"
# Direkt als Datei: Der Bau-Python kennt das Paket ki_dev noch nicht.
build_lock_python() { "$python" -I "$repo/src/ki_dev/build_lock.py" "$@"; }

# Kennung aus Zeit und Commit; das Muster prüft ki_dev.runtime_version
# beim Schreiben des Markers. Zeit über Python: BSD-date kennt keine
# Mikrosekunden.
version_id() {
  local top commit changes stamp suffix=
  top=$(git -C "$repo" rev-parse --show-toplevel 2>/dev/null) &&
    [[ "$top" -ef "$repo" ]] &&
    commit=$(git -C "$repo" rev-parse --verify HEAD 2>/dev/null) ||
    fail "setup-runtime: $repo ist kein Git-Arbeitsbaum mit Commit."
  changes=$(git -C "$repo" status --porcelain) ||
    fail 'setup-runtime: git status fehlgeschlagen.'
  if [[ -n "$changes" ]]; then suffix=-dirty; fi
  stamp=$("$python" -I -c 'from datetime import datetime, timezone
print(datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"))') ||
    fail 'setup-runtime: Zeitstempel nicht ermittelbar.'
  printf '%s\n' "$stamp-${commit:0:12}$suffix"
}

# Vor jeder Änderung: fehlt (create), bleibt (keep) oder Altziel (migrate).
link_action() {
  if [[ -L "$link" ]]; then
    case $(readlink "$link") in
      "$entry") printf 'keep\n'; return ;;
      "$legacy_entry") printf 'migrate\n'; return ;;
    esac
  elif [[ ! -e "$link" ]]; then
    printf 'create\n'
    return
  fi
  fail "Vorhandenes $link gehört nicht zu dieser Installation."
}

# Ein unfertiger Versionsordner wird nie wählbar und wird entfernt.
remove_unfinished() {
  local status=$?
  trap - EXIT
  if [[ $status -ne 0 ]]; then
    rm -rf -- "$version" ||
      printf 'setup-runtime: unfertige Version %s nicht entfernt.\n' "$version" >&2
  fi
  exit "$status"
}

# Isolierter Einstieg: auch geerbtes PYTHONPATH darf kein Arbeitsrepo laden.
# Er startet den Interpreter seiner Version, nie über current.
write_entry() {
  "$version/venv/bin/python" -I - "$version/venv" <<'PY'
from pathlib import Path
import shlex
import sys

runtime = Path(sys.argv[1])
entry = runtime / "bin/ki-dev"
entry.write_text(
    "#!/bin/sh\nunset PYTHONPATH PYTHONHOME\nexec "
    + shlex.quote(str(runtime / "bin/python"))
    + " -I -c 'from ki_dev.cli import main; main()' \"$@\"\n"
)
entry.chmod(0o755)
PY
}

# Eigene Kopie: Arbeitsbaum und Merges ändern den Launcher laufender Läufe
# nicht.
install_launcher() {
  local target="$version/agent-container"
  mkdir -p "$target/scripts" "$target/docker"
  cp "$repo"/compose.yaml "$repo"/compose.fresh.yaml \
    "$repo"/compose.transcripts.yaml \
    "$repo"/compose.workdir.yaml "$target/"
  cp "$repo/scripts/agent-container" "$target/scripts/"
  cp -R "$repo/scripts/lib" "$target/scripts/"
  cp -R "$repo/docker/agent-settings" "$target/docker/"
}

# Atomar umsetzen: temporärer Symlink, dann os.replace (portabel, kein mv -T).
migrate_link() {
  "$python" -I - "$entry" "$link" <<'PY'
import os
import sys

entry, link = sys.argv[1:]
temporary = f"{link}.{os.getpid()}"
os.symlink(entry, temporary)
os.replace(temporary, link)
PY
}

[[ "$data" == /* ]] || fail 'XDG_DATA_HOME muss ein absoluter Pfad sein.'

# Auch Symlink-Pfade dürfen die Betriebsinstallation nicht ins Repo legen.
"$python" -I - "$data" "$repo" <<'PY'
from pathlib import Path
import sys

if sys.version_info < (3, 12):
    sys.exit("Python >= 3.12 erforderlich.")
data, repo = map(lambda value: Path(value).resolve(), sys.argv[1:])
if data == repo or repo in data.parents:
    sys.exit("Betriebsinstallation muss außerhalb des Quellrepos liegen.")
PY

id=$(version_id)
commit=${id#*Z-}
commit=${commit%-dirty}
dirty=()
if [[ "$id" == *-dirty ]]; then dirty=(--dirty); fi
action=$(link_action)

# Bis Skriptende gehalten; ein zweiter Bau endet hier mit Exit 3.
hold_build_lock "$data" runtime "$repo" "$commit"
mkdir -p "$data/versions"
version="$data/versions/$id"
mkdir -- "$version" || fail "setup-runtime: $version ist schon vorhanden."
trap remove_unfinished EXIT
"$python" -I -m venv "$version/venv"
# Frischer venv je Version; kein -e: Arbeitsbaumänderungen wirken erst
# nach dem nächsten Bau.
"$version/venv/bin/python" -I -m pip install "$repo"
# Abhängigkeits-Hash des Quellstands; die Version enthält kein
# pyproject.toml, check-image vergleicht ihn mit dem Image-Label.
"$version/venv/bin/python" -I -m ki_dev.agent_image_sources deps \
  "$repo/src/ki_dev" > "$version/agent-deps"
# Agent-Image-Tag des Quellstands; die Version enthält keine Bauquellen,
# agent_image_sources.image_tag liest ihn dort.
"$version/venv/bin/python" -I -m ki_dev.agent_image_sources tag \
  "$repo" > "$version/agent-image"
write_entry
install_launcher
"$version/venv/bin/python" -I -m ki_dev.runtime_version write "$version" \
  --commit "$commit" ${dirty[@]+"${dirty[@]}"}
trap - EXIT

# Bereinigung vor activate: current zeigt noch auf die vorige Version, so
# bleibt auch das Ziel des Rückfallbefehls erhalten.
cleanup_status=0
"$version/venv/bin/python" -I -m ki_dev.runtime_cleanup || cleanup_status=$?

"$version/venv/bin/python" -I -m ki_dev.runtime_version activate "$version"
case $action in
  create)
    mkdir -p "$HOME/.local/bin"
    ln -s "$entry" "$link"
    ;;
  migrate)
    migrate_link
    printf '%s\n' "Altbestand $data/venv und $data/agent-container kann von Hand entfernt werden, sobald kein alter Prozess mehr läuft."
    ;;
esac
printf 'Installiert: %s\nPATH muss %s enthalten.\n' "$link" "$HOME/.local/bin"
if [[ $cleanup_status -ne 0 ]]; then
  fail 'setup-runtime: Bereinigung fehlgeschlagen; neue Version ist aktiv.'
fi
