#!/usr/bin/env bash
# Startblock „Beispiel mit Agenten“ im ki-dev-Klon prüfen.
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

main() {
  local work excerpt
  if [[ "${README_LIVE:-}" != 1 ]]; then
    readme_test_missing \
      "braucht angemeldete Agenten-CLIs (make readme-live)" \
      "needs logged-in agent CLIs (make readme-live)"
  fi
  # Bis zur bestandenen Prüfung gilt der aktuelle Lauf als fehlgeschlagen.
  readme_write_entry 3-agenten.sh failed "" "" ""
  readme_run 3-agenten.sh
  excerpt="$README_LOG.auszug"
  finished_excerpt "$README_LOG" >"$excerpt"
  work="$(set -e; readme_workdir)"
  export README_LIVE_PROFILE="$work/.ki-dev/profiles/default.toml"
  check_main "$work/../app"
  readme_result passed "$excerpt"
}

finished_excerpt() {
  python3 - "$1" <<'PY'
import json
import re
import sys
from pathlib import Path

log = Path(sys.argv[1]).read_text(encoding="utf-8")
start = re.search(r"^\{$", log, re.MULTILINE)
if start is None:
    sys.exit("Endzustand des Starts fehlt in der Ausgabe")
result, _ = json.JSONDecoder().raw_decode(log, start.start())
status = result["status"]
if status != "finished":
    sys.exit(f"Lauf meldet {status!r} statt finished")
print(json.dumps({"status": status}, indent=2))
PY
}

check_main() (
  local tree
  tree="$(mktemp -d "${TMPDIR:-/tmp}/ki-dev.XXXXXX")"
  trap 'rm -rf -- "$tree"' EXIT
  git -C "$1" archive main | tar -x -C "$tree"
  cd "$tree"
  python3 "$README_REPO_DIR/examples/rounding/recheck_cases.py"
)

main "$@"
