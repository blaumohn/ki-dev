# Prüfung des Agent-Images vor shell und run (check-image).
# Docker lädt ki-dev-agent nie aus einer Registry (compose.yaml:
# pull_policy: never); ein fehlendes Image meldet der Launcher mit Tag
# und Baubefehl.
#
# bd kommt nur aus dem Image; sein Label ki-dev.bd-commit muss dem
# gepinnten BD_COMMIT aus src/ki_dev/tool-versions.json gleichen.
# Das Image enthält kein ki-dev, nur dessen Abhängigkeiten; sein Label
# ki-dev.deps muss dem Abhängigkeits-Hash des wirksamen ki_dev gleichen
# (eigenes src/ki_dev des Arbeitsordners mit --workdir, sonst das Paket
# aus find_launcher_package), auch bei KI_DEV_AGENT_IMAGE.
#
# Exitcodes: 0 Image vorhanden und aktuell, 1 Paket oder Hash nicht
# bestimmbar, 4 Image fehlt, 5 Image veraltet (bd-Fassung oder
# Abhängigkeiten weichen ab), 3 Docker nicht erreichbar.

IMAGE_MISSING_EXIT=4
IMAGE_STALE_EXIT=5
DOCKER_UNREACHABLE_EXIT=3
# Beide Labels aus einem Aufruf; | trennt, weil ein leeres Label sonst
# beim Aufteilen an Leerraum verschwände.
IMAGE_LABELS_FORMAT='{{index .Config.Labels "ki-dev.bd-commit"}}|{{index .Config.Labels "ki-dev.deps"}}'

# Normalfall: genau ein Docker-Aufruf, der Vorhandensein und Label liefert.
# Erst wenn `image inspect` scheitert, unterscheidet `docker info`, ob das
# Image fehlt oder Docker nicht antwortet. Label (stdout) und Fehlerzeile
# (stderr) bleiben getrennt. Voraussetzung: find_launcher_package lief.
check_image() {
  local labels bd_label deps_label detail error_file status=0
  if ! command -v docker >/dev/null 2>&1; then
    report_docker_unreachable "docker liegt nicht im PATH."
  fi
  error_file="$(mktemp)"
  labels="$(docker image inspect --format "$IMAGE_LABELS_FORMAT" "$image_name" 2>"$error_file")" || status=$?
  detail="$(<"$error_file")"
  rm -f -- "$error_file"
  if [[ $status == 0 ]]; then
    IFS='|' read -r bd_label deps_label <<< "$labels"
    check_bd_commit "$bd_label"
    check_dependencies "$deps_label"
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

# Erst bei vorhandenem Image und passendem bd: Hash des wirksamen ki_dev;
# ist er nicht bestimmbar, nennt Python den Pfad (Exit 1).
check_dependencies() {
  local label="$1" package="$launcher_package" deps
  if [[ -n "$workdir" && -d "$workdir/src/ki_dev" ]]; then
    package="$workdir/src/ki_dev"
  fi
  deps="$(package_dependency_digest "$package")" || exit 1
  if [[ "$label" != "$deps" ]]; then
    report_dependencies_stale "$label" "$deps"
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

report_dependencies_stale() {
  local label="${1:0:12}" deps="${2:0:12}" command_line
  command_line="$(image_build_command)"
  echo "agent-container: Agent-Image $image_name passt nicht zu ki_dev" \
    "(Label ki-dev.deps ${label:-fehlt}, ki_dev $deps); neu bauen mit: $command_line" >&2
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
