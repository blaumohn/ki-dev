# Bausperre für Runtime- und Image-Bau (src/ki_dev/build_lock.py).
#
# Der Aufrufer definiert build_lock_python, den Aufruf des Helfers. fd 9
# bleibt bis Skriptende offen und geht an alle Kinder des Baus: Die Sperre
# lebt, solange ein Prozess des Baus lebt. Lesend und schreibend geöffnet
# (<>), damit ein belegter acquire die Auskunft des laufenden Baus liest.

# hold_build_lock DATA KIND REPO [COMMIT]; belegt: Skriptende mit Exit 3.
hold_build_lock() {
  local data="$1" kind="$2" repo="$3" commit="${4:-}" lock
  local commit_args=()
  if [[ -n "$commit" ]]; then commit_args=(--commit "$commit"); fi
  mkdir -p -- "$data"
  lock="$(build_lock_python path "$data")" || exit 1
  exec 9<>"$lock"
  build_lock_python acquire --fd 9 --kind "$kind" --repo "$repo" \
    ${commit_args[@]+"${commit_args[@]}"} --pid "$$" || exit $?
}
