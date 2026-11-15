#!/usr/bin/env bash
# Test für readme-scripts/5-starten.sh, nach 3-auftrag.sh und
# 4-rollen.sh in derselben Shell wie bei einem Besucher: Arbeits-Worktree
# und Profil passen zum Start, der Lauf kommt bis zum ersten
# Agentenaufruf. Dort stehen Platzhalter statt codex und claude
# (readme_without_agents); der Lauf hält mit ihrem Fehler an. Den
# echten Lauf prüft test_9_ergebnis.sh mit README_LIVE=1.
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

main() {
  readme_without_agents
  readme_run 3-auftrag.sh 4-rollen.sh 5-starten.sh
  stops_at_first_agent_call "$README_LOG"
  readme_test_missing \
    "der erste Agentenaufruf braucht angemeldete Agenten-CLIs; bis dahin ausgeführt" \
    "the first agent call needs logged-in agent CLIs; run up to there"
}

# `ki-dev -f implement` gibt den Endzustand als JSON-Objekt ab einer
# Zeile "{" aus; erwartet: Halt im Worker-Schritt am Fehler des
# Platzhalters, also nach dem Start des ersten Agentenaufrufs.
stops_at_first_agent_call() {
  python3 "$README_REPO_DIR/tests/readme/end_state.py" \
    "$1" version-fix
}

main "$@"
