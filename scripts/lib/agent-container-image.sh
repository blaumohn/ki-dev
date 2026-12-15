# Prüfung des Agent-Images vor shell und run (check-image).
# Docker lädt ki-dev-agent nie aus einer Registry (compose.yaml:
# pull_policy: never); ein fehlendes Image meldet der Launcher mit Tag
# und Baubefehl.
#
# bd kommt nur aus dem Image; sein Label ki-dev.bd-commit muss dem
# gepinnten BD_COMMIT aus src/ki_dev/tool-versions.json gleichen.
#
# Exitcodes: 0 Image vorhanden und aktuell, 4 Image fehlt, 5 Image veraltet
# (bd-Fassung weicht ab), 3 Docker nicht erreichbar.

IMAGE_MISSING_EXIT=4
IMAGE_STALE_EXIT=5
DOCKER_UNREACHABLE_EXIT=3
BD_COMMIT_LABEL_FORMAT='{{index .Config.Labels "ki-dev.bd-commit"}}'

# Normalfall: genau ein Docker-Aufruf, der Vorhandensein und Label liefert.
# Erst wenn `image inspect` scheitert, unterscheidet `docker info`, ob das
# Image fehlt oder Docker nicht antwortet. Label (stdout) und Fehlerzeile
# (stderr) bleiben getrennt.
check_image() {
  local label detail error_file status=0
  if ! command -v docker >/dev/null 2>&1; then
    report_docker_unreachable "docker liegt nicht im PATH."
  fi
  error_file="$(mktemp)"
  label="$(docker image inspect --format "$BD_COMMIT_LABEL_FORMAT" "$image_name" 2>"$error_file")" || status=$?
  detail="$(<"$error_file")"
  rm -f -- "$error_file"
  if [[ $status == 0 ]]; then
    check_bd_commit "$label"
    return 0
  fi
  if docker info >/dev/null 2>&1; then
    report_image_missing
  fi
  report_docker_unreachable "${detail%%$'\n'*}"
}

# Erst bei vorhandenem Image: die gepinnte Fassung liest Python aus
# tool-versions.json; ohne lesbare Fassung kein Start.
check_bd_commit() {
  local label="$1" pinned
  if ! pinned="$(tool_version_build_args | sed -n 's/^BD_COMMIT=//p')" ||
     [[ -z "$pinned" ]]; then
    echo "agent-container: gepinnte bd-Fassung nicht lesbar" \
      "(python -m ki_dev.tool_versions)." >&2
    exit 1
  fi
  if [[ "$label" != "$pinned" ]]; then
    report_image_stale "$label" "$pinned"
  fi
}

report_docker_unreachable() {
  local message="${1:-keine Meldung von Docker}"
  echo "agent-container: Docker nicht erreichbar: $message" >&2
  exit "$DOCKER_UNREACHABLE_EXIT"
}

report_image_missing() {
  local command_line
  command_line="$(image_build_command)"
  echo "agent-container: Agent-Image $image_name fehlt; bauen mit: $command_line" >&2
  echo "Image-Tag: $image_name" >&2
  echo "Docker lädt es nicht aus einer Registry (pull_policy: never)." >&2
  echo "Baubefehl: $command_line" >&2
  exit "$IMAGE_MISSING_EXIT"
}

report_image_stale() {
  local label="${1:0:7}" pinned="${2:0:7}" command_line
  command_line="$(image_build_command)"
  echo "agent-container: Agent-Image $image_name ist veraltet" \
    "(bd ${label:-ohne Label}, gepinnt $pinned); neu bauen mit: $command_line" >&2
  echo "Baubefehl: $command_line" >&2
  exit "$IMAGE_STALE_EXIT"
}

# Der Bau läuft im ki-dev-Checkout. Eine installierte Version nennt nie den
# Pfad ihrer Runtime-Kopie, die kein Bauort ist.
image_build_command() {
  local launcher prefix="" suffix=""
  if [[ -f "${repo_dir%/*}/runtime.json" ]]; then
    launcher="scripts/agent-container"
    suffix=" (im ki-dev-Checkout)"
  else
    launcher="$(printf '%q' "$repo_dir/scripts/agent-container")"
  fi
  if [[ -n "${KI_DEV_AGENT_IMAGE:-}" ]]; then
    prefix="KI_DEV_AGENT_IMAGE=$(printf '%q' "$image_name") "
  fi
  printf '%s%s build%s\n' "$prefix" "$launcher" "$suffix"
}
