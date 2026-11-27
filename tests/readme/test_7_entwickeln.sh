#!/usr/bin/env bash
# Stub für readme-scripts/7-entwickeln.sh.
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

readme_test_missing \
  "make readme-check ist dieser Lauf" \
  "make readme-check is this run"
