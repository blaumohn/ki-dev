# Netze ki-dev-agent-<Schlüssel>_default, die ältere Versionen je Checkout
# angelegt haben (compose.yaml nutzt jetzt das Standardnetz bridge).
# prune entfernt nur diese Netze und nur ohne Container; Netze anderer
# Projekte bleiben unberührt.

AGENT_NETWORK_PATTERN='^ki-dev-agent-[0-9]+_default$'

# Rückgabe 1: Netze gefunden, aber ohne Terminal und ohne --yes nicht
# entfernt, oder docker network rm gescheitert.
prune_networks() {
  local assume_yes="$1" network users answer
  local unused=() busy=()
  while IFS= read -r network; do
    if [[ ! $network =~ $AGENT_NETWORK_PATTERN ]]; then continue; fi
    users="$(docker ps -a --filter "network=$network" --format '{{.Names}}')"
    if [[ -n "$users" ]]; then
      busy+=("$network (Container: ${users//$'\n'/, })")
      continue
    fi
    unused+=("$network")
  done <<< "$(docker network ls --format '{{.Name}}')"
  if [[ ${#busy[@]} -gt 0 ]]; then
    echo "Netz in Benutzung, übersprungen:"
    printf '  %s\n' "${busy[@]}"
  fi
  if [[ ${#unused[@]} == 0 ]]; then return 0; fi
  echo "Ungenutzte Netze von Agent-Containern:"
  printf '  %s\n' "${unused[@]}"
  if [[ $assume_yes == 0 ]]; then
    if [[ ! -t 0 ]]; then
      echo "Netze nicht entfernt; ohne Terminal: scripts/agent-container prune --yes" >&2
      return 1
    fi
    read -r -p "Netze entfernen? [j/N] " answer || answer=""
    if [[ $answer != [jJ] ]]; then
      echo "Keine Netze entfernt."
      return 0
    fi
  fi
  if ! docker network rm "${unused[@]}" >/dev/null; then
    echo "agent-container: Netze nicht entfernt; siehe Docker-Meldung." >&2
    return 1
  fi
}
