#!/usr/bin/env bash
# Installiert die geprüfte Claude-Code-CLI in der Version aus
# src/ki_dev/tool-versions.json nach .venv/bin. Globale Installationen
# bleiben unverändert; die Anmeldung (~/.claude) teilt sie mit ihnen.
# ki-dev startet nur diese Version (adapter/executors/base.py). Codex
# installiert das Skript nicht mehr: Der Codex-Adapter wird nicht mehr
# gewartet (ki-dev-ablauf-locy).
set -euo pipefail

repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
bin="$repo/.venv/bin"
prefix="$repo/.venv/agents"

fail() { printf '%s\n' "$*" >&2; exit 1; }

[[ -x "$bin/python" ]] || fail "Zuerst make setup ausführen (.venv fehlt)."
command -v npm >/dev/null ||
  fail "npm fehlt: Node.js mit npm installieren (https://nodejs.org)."

# Aufruf aus dem Makefile mit CLAUDE_VERSION.
(( $# == 1 )) || fail "Aufruf: $0 CLAUDE_VERSION"
claude="$1"

installed() {
  [[ -x "$bin/claude" ]] &&
    [[ "$("$bin/claude" --version)" == "$claude (Claude Code)" ]]
}

if ! installed; then
  npm install --prefix "$prefix" --save-exact --no-fund --no-audit \
    --loglevel=error "@anthropic-ai/claude-code@$claude"
  ln -sf "../agents/node_modules/.bin/claude" "$bin/claude"
  installed || fail "Installierte Claude-CLI meldet eine andere Version."
fi
printf 'claude %s in %s\n' "$claude" "$bin"
