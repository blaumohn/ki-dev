#!/usr/bin/env bash
# Einrichtung im leeren Verzeichnis: Klon, venv und beide CLIs.
# Die optionale Demo hat ihren eigenen Test: test_8_demo.sh.
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

readme_run 1-setup.sh
excerpt="$README_LOG.auszug"
NO_COLOR=1 COLUMNS=100 "$PWD/ki-dev/.venv/bin/ki-dev" --help \
  | sed -n 's/^[[:space:]]*\(Usage: .*[^[:space:]]\)[[:space:]]*$/\1/p' \
  >"$excerpt"
test -s "$excerpt"
"$PWD/ki-dev/.venv/bin/bd" --version | sed 's/ ([^()]*)$//' >>"$excerpt"
readme_result passed "$excerpt"
