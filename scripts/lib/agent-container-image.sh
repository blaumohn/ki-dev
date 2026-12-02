# Prüfung des Agent-Images vor shell und run (check-image).
# Docker lädt ki-dev-agent nie aus einer Registry (compose.yaml:
# pull_policy: never); ein fehlendes Image meldet der Launcher mit Tag
# und Baubefehl.
#
# Exitcodes: 0 Image vorhanden, 4 Image fehlt, 3 Docker nicht erreichbar.

IMAGE_MISSING_EXIT=4
DOCKER_UNREACHABLE_EXIT=3

# Normalfall: genau ein Docker-Aufruf. Erst wenn `image inspect` scheitert,
# unterscheidet `docker info`, ob das Image fehlt oder Docker nicht antwortet.
check_image() {
  local detail
  if ! command -v docker >/dev/null 2>&1; then
    report_docker_unreachable "docker liegt nicht im PATH."
  fi
  if detail="$(docker image inspect "$image_name" 2>&1 >/dev/null)"; then
    return 0
  fi
  if docker info >/dev/null 2>&1; then
    report_image_missing
  fi
  report_docker_unreachable "${detail%%$'\n'*}"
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
