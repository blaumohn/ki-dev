# Worktree mode of scripts/agent-container.
# Host and container share the path, so gitdir files, session folders and
# profile paths need no translation. Everything the host later executes or
# git reads as configuration stays read-only inside the container.

# A path Docker does not share with its VM arrives as an empty directory;
# without this check the agent would start and work in it.
WORKDIR_GUARD='if ! git rev-parse --git-dir >/dev/null; then
  echo "agent-container: Worktree $PWD ist im Container nicht nutzbar; liegt er in einem für Docker freigegebenen Ordner?" >&2
  exit 125
fi
exec "$@"'

set_workdir() {
  workdir="$(cd -- "$1" 2>/dev/null && pwd -P)" || usage_error "kein Verzeichnis: '$1'"
  git_common="$(git -C "$workdir" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)" ||
    usage_error "kein Git-Worktree: '$workdir'"
  git_dir="$(git -C "$workdir" rev-parse --path-format=absolute --git-dir)"
  target_repo="$(dirname -- "$git_common")"
  if [[ "$workdir" == *:* || "$git_common" == *:* ]]; then
    usage_error "nicht unterstützter Pfad für --workdir: '$workdir'"
  fi
}

validate_readonly_workdir() {
  if [[ -z "$workdir" || "$1" != run ]]; then
    usage_error "--workdir-readonly benötigt --workdir und run"
  fi
}

# Modus ohne Arbeitsordner des Laufs (Rolle mit worktree = "none"): der
# Container sieht nur DIR, keinen Worktree, keine Referenzen, keine
# Mount-Dateien und keine Beads.
set_empty_workdir() {
  empty_workdir="$(cd -- "$1" 2>/dev/null && pwd -P)" || usage_error "kein Verzeichnis: '$1'"
  if [[ "$1" == *:* || "$empty_workdir" == *:* ]]; then
    usage_error "nicht unterstützter Pfad für --empty-workdir: '$1'"
  fi
}

validate_empty_workdir() {
  if [[ -n "$workdir" || "$workdir_readonly" == true || -n "$beads_source" ||
        ${#mount_files[@]} -gt 0 || ${#ro_sources[@]} -gt 0 ]]; then
    usage_error "--empty-workdir schließt --workdir, --workdir-readonly, --mount, --mount-ro und --beads-source aus"
  fi
  if [[ "$1" != run ]]; then
    usage_error "--empty-workdir gilt nur für run"
  fi
}

add_empty_workdir_args() {
  bind_launcher_package
  bind_rw "$empty_workdir"
  run_args+=(-w "$empty_workdir")
  add_blind_home "$1"
}

# Blindes Home (ki_dev.agent_blind_home): Home und venv als anonyme
# Volumes des Aufrufs, in den Anmeldeordnern AUTH_ROOT/.claude, .codex
# und .gemini nur Anmelde- und Konfigurationsdateien, als
# /run/claude-host.json eine Kopie ohne Projektverlauf. Scheitert ein
# Schritt, startet kein Container ohne Maskierung.
add_blind_home() {
  local auth_root="$1" overlay_dir="$cache_dir/compose"
  local overlay="$overlay_dir/blind-$$.json"
  local state="$overlay_dir/claude-state-$$.json"
  remove_stale_pid_files "$overlay_dir" blind
  remove_stale_pid_files "$overlay_dir" claude-state
  host_python -m ki_dev.agent_blind_home overlay "$auth_root" > "$overlay" || exit $?
  if [[ $mode != test ]]; then
    compose_files+=(-f "$repo_dir/compose.fresh.yaml")
  fi
  compose_files+=(-f "$overlay")
  # export_compose_env setzt KI_DEV_CLAUDE_STATE nur bei vorhandener
  # Hostdatei.
  if [[ -n "${KI_DEV_CLAUDE_STATE:-}" ]]; then
    (
      umask 077
      host_python -m ki_dev.agent_blind_home claude-state "$KI_DEV_CLAUDE_STATE" > "$state"
    ) || exit $?
    export KI_DEV_CLAUDE_STATE="$state"
  fi
}

# Dateien PREFIX-PID.json beendeter Aufrufe; die PID übergibt exec an
# docker compose.
remove_stale_pid_files() {
  local dir="$1" prefix="$2" file pid
  mkdir -p "$dir"
  for file in "$dir/$prefix"-*.json; do
    if [[ ! -f "$file" ]]; then continue; fi
    pid="${file##*/"$prefix"-}"
    pid="${pid%.json}"
    if ! kill -0 "$pid" 2>/dev/null; then rm -f -- "$file"; fi
  done
}

# Paket ki_dev für den Container: das aus KI_DEV_AGENT_PACKAGE (ein Lauf
# nennt dort das Paket seines Prozesses), sonst das dieses Launchers: in
# einer installierten Version das eine Paket im venv derselben Version,
# sonst src/ki_dev des Checkouts. Ohne genau einen Treffer endet der
# Launcher vor docker.
find_launcher_package() {
  local searched candidates=() candidate
  if [[ -n "${KI_DEV_AGENT_PACKAGE:-}" ]]; then
    searched="$KI_DEV_AGENT_PACKAGE"
    if [[ -d "$searched" ]]; then candidates+=("$searched"); fi
  elif [[ -f "${repo_dir%/*}/runtime.json" ]]; then
    searched="${repo_dir%/*}/venv/lib/python*/site-packages/ki_dev"
    for candidate in "${repo_dir%/*}"/venv/lib/python*/site-packages/ki_dev; do
      if [[ -d "$candidate" ]]; then candidates+=("$candidate"); fi
    done
  else
    searched="$repo_dir/src/ki_dev"
    if [[ -d "$searched" ]]; then candidates+=("$searched"); fi
  fi
  if [[ ${#candidates[@]} == 0 ]]; then
    echo "agent-container: Paket ki_dev des Launchers nicht gefunden: $searched" >&2
    exit 1
  fi
  if [[ ${#candidates[@]} != 1 ]]; then
    echo "agent-container: Paket ki_dev des Launchers mehrdeutig: $searched" >&2
    exit 1
  fi
  launcher_package="${candidates[0]}"
}

# Mount order does not matter: Docker sorts mounts by target depth.
add_workdir_args() {
  compose_files+=(-f "$repo_dir/compose.workdir.yaml")
  if [[ $session_mounts == true ]]; then add_session_mounts "$1"; fi
  run_args+=(-w "$workdir")
  # Das ki_dev des Launchers geht einer älteren Kopie im venv vor; ein
  # eigenes src/ki_dev des Arbeitsordners (ki-dev selbst) behält Vorrang.
  run_args+=(-v "$launcher_package:/opt/ki-dev/ki_dev:ro")
  if [[ -d "$workdir/src" ]]; then
    run_args+=(-e "PYTHONPATH=$workdir/src:/opt/ki-dev")
  else
    run_args+=(-e "PYTHONPATH=/opt/ki-dev")
  fi
  if [[ "$workdir_readonly" == true ]]; then
    bind_ro "$workdir"
    bind_ro "$git_common"
    mkdir -p -- "$git_dir/ki-dev-calls"
    bind_rw "$git_dir/ki-dev-calls"
  else
    bind_rw "$workdir"
    bind_rw "$git_common"
  fi
  if [[ "$workdir_readonly" != true ||
        "$workdir/.git" != "$git_common" ]]; then
    bind_ro "$workdir/.git"
  fi
  bind_ro "$git_common/config"
  bind_ro "$git_common/hooks"
  if [[ "$git_dir" != "$git_common" ]]; then
    bind_ro "$git_dir/commondir"
    bind_ro "$git_dir/gitdir"
  fi
  if [[ -n "$beads_source" ]]; then
    run_args+=(-v "$beads_source:$target_repo/.beads")
    bind_ro "$target_repo/.beads/hooks"
    bind_ro "$target_repo/.beads/config.yaml"
  elif [[ "$workdir" == "$target_repo" && -d "$target_repo/.beads" ]]; then
    # Im Hauptcheckout verdeckt das Worktree-Mount sonst die Daten nicht.
    run_args+=(--tmpfs "$target_repo/.beads:ro")
  fi
}

# Roh-Sitzungen des Hosts (ki_dev.agent_session_mounts): AUTH_ROOT/
# .claude/projects und .codex/sessions nur lesend, schreibbar nur der
# Projektordner dieses Arbeitsordners. Docker legt im nur lesenden Bind
# keinen Mountpunkt an, daher entstehen die schreibbaren Ordner vorher.
# Scheitert ein Schritt, startet kein Container.
add_session_mounts() {
  local auth_root="$1" overlay_dir="$cache_dir/compose" sources source
  local overlay="$overlay_dir/sessions-$$.json"
  remove_stale_pid_files "$overlay_dir" sessions
  host_python -m ki_dev.agent_session_mounts "$auth_root" "$workdir" > "$overlay" || exit $?
  sources="$(host_python -m ki_dev.agent_session_mounts --writable-sources "$auth_root" "$workdir")" || exit $?
  while IFS= read -r source; do
    if [[ -n "$source" ]]; then mkdir -p -- "$source" || exit $?; fi
  done <<< "$sources"
  compose_files+=(-f "$overlay")
}

bind_rw() {
  run_args+=(-v "$1:$1")
}

bind_ro() {
  if [[ -e "$1" ]]; then run_args+=(-v "$1:$1:ro"); fi
}

stop_container() {
  if [[ $# != 1 ]]; then usage_error "stop requires a container name"; fi
  # After Ctrl-C Compose removes the container too; rm then reports
  # "removal already in progress" for a moment. A missing container is fine.
  local attempt
  for attempt in 1 2 3 4 5; do
    if docker rm -f "$1" >/dev/null 2>&1; then return; fi
    sleep 1
  done
  docker rm -f "$1" >/dev/null
}
