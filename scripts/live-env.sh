#!/usr/bin/env bash
# Gemeinsame Umgebung für echte CLI-Läufe, ohne Renderer-Abhängigkeit.
set -eu

bin=$1
shift
unset KI_DEV_FLOW_PATH
for name in $(compgen -e); do
  case "$name" in
    CLAUDECODE|CLAUDE_CODE_*|CLAUDE_EFFORT|CLAUDE_PID)
      unset "$name" ;;
  esac
done
# Container-Launcher vor einem bereits vorhandenen venv erhalten.
case ":$PATH:" in
  *":$bin:"*) ;;
  *) export PATH="$bin:$PATH" ;;
esac
exec "$@"
