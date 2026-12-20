# Einrichtung von ki-dev. Voraussetzungen: python3 (>= 3.12), git, go, C-Compiler.
#
# Verfügbare Ziele:
#   make setup          venv, ki-dev und bd anlegen
#   make setup-agents   geprüfte Claude-CLI nach .venv/bin (braucht npm)
#   make setup-runtime  eigenes Betriebs-venv und ~/.local/bin/ki-dev
#   make runtime-list   installierte Runtime-Versionen, aktive mit *
#   make runtime-use VERSION=ID  current auf eine fertige Version umschalten
#   make beispiel       Beispiel rounding ohne Agenten und Konten vorführen
#   make demo           Mock-Lauf ohne Anbieterzugang
#   make test           Tests und Lint
#   make live-test      Einzelne pytest-Live-Tests (KI_DEV_LIVE=1)
#   make spec-test      Anforderungstests mit Ergebnismatrix (dürfen rot sein)
#   make readme-check   README-Befehle im Wegwerf-Container, setzt Statuszeilen (braucht Docker)
#   make readme-live    README-Beispiel mit echten Agenten (verbraucht Tokens; claude angemeldet)
#   make readme-render  Statuszeilen und Auszüge in README und Beispielseite aus den Ergebnissen setzen
#   make readme-accept  Laufergebnisse nach Rückfrage committen (Diff zeigen, dann j/N)
#   make beads-comments-lint  Kommentare in bd und Kommentar-Journal prüfen
#   make clean          Temporäre Dateien und venv entfernen

.DEFAULT_GOAL := help

version     = $(shell sed -n 's/.*"$(1)": "\(.*\)".*/\1/p' src/ki_dev/tool-versions.json)
BIN        := $(CURDIR)/.venv/bin
RENDER     := $(MAKE) -s --no-print-directory readme-render
CHECK      := docker compose -f compose.readme-check.yaml
# Namenlose Vorgänger des Prüfimages nach erfolgreichem Build (Label im Dockerfile).
IMAGE_PRUNE := docker image prune -f --filter label=ki-dev.image=readme-check

.PHONY: help
help:
	@sed -n '1,/^$$/s/^# \{0,1\}//p' $(firstword $(MAKEFILE_LIST))

.PHONY: setup setup-agents setup-runtime runtime-list runtime-use beispiel demo test spec-test readme-check readme-live readme-render readme-accept beads-comments-lint clean

setup: .venv/bin/ki-dev setup-bd

# Baut eine neue Version unter DATA/versions/ID (venv und Launcher) und
# schaltet erst nach erfolgreichem Bau den Verweis DATA/current um. Bau und
# Umschalten laufen ohne Pause neben laufenden Läufen; sie behalten ihre
# Version. Die Ausgabe nennt den Rückfallbefehl auf die vorige Version.
# Vor dem Umschalten bereinigt ki_dev.runtime_cleanup alte Versionen, die
# weder aktiv noch von Prozess oder offenem Lauf gebraucht sind (Sperre
# DATA/versions.lock; ohne DATA/runs-dirs setzt sie aus). Anzeige mit
# make runtime-list, Umschalten mit make runtime-use VERSION=ID.
setup-runtime:
	bash scripts/setup-runtime.sh

# Python des Repo-venv, nicht DATA/current: Ältere Versionen kennen nur
# write und activate. Kennungsmuster und Ablage prüft runtime_version.
runtime-list: .venv/bin/ki-dev
	@"$(BIN)/python" -m ki_dev.runtime_version list

runtime-use: .venv/bin/ki-dev
	@"$(BIN)/python" -m ki_dev.runtime_version use "$(VERSION)"

# Fehlende VERSION beim Einlesen melden, vor jeder Voraussetzung.
ifneq ($(filter runtime-use,$(MAKECMDGOALS)),)
ifeq ($(strip $(VERSION)),)
$(error runtime-use braucht VERSION=ID (Liste: make runtime-list))
endif
endif

.venv/bin/ki-dev:
	python3 -m venv .venv
	$(BIN)/pip install -e '.[test]'

# Vorhandenen Stand bei jedem Aufruf prüfen, unabhängig von Dateizeitstempeln.
.PHONY: setup-bd
setup-bd: .venv/bin/ki-dev
	@"$(BIN)/python" scripts/setup_beads.py

# Claude-CLI in der Version aus tool-versions.json; ki-dev ruft keine
# andere auf. Globale Installationen bleiben unverändert.
setup-agents: .venv/bin/ki-dev
	@bash scripts/setup-agents.sh $(call version,CLAUDE_VERSION)

# Zwei Läufe mit vorgegebenen Antworten: Abkürzung hält vor main, Lösung
# wird übernommen. Tests, Nachrechnen und Git laufen echt.
# Weitere Beispiele und Aufnahmen: docs/beispiele/README.md.
beispiel: setup
	PATH="$(BIN):$$PATH" examples/vorfuehren.sh

demo: setup
	PATH="$(BIN):$$PATH" scripts/demo-mock-lauf.sh

test: setup
	PATH=$(BIN):$$PATH $(BIN)/pytest -q
	$(BIN)/ruff check .

# Checkout statt installierter Runtime; keine Agenten ohne Opt-in.
.PHONY: live-test
live-test:
	@test "$$KI_DEV_LIVE" = 1 || \
	  { echo 'live-test braucht KI_DEV_LIVE=1'; exit 2; }
	@bash scripts/live-env.sh "$(BIN)" \
	  "$(BIN)/python" -m pytest -m live tests/live

# Soll-/Istprüfung über die öffentliche CLI; rote Anforderungen sind ein
# zulässiges Ergebnis und deshalb weder Teil von test noch readme-check.
# Bericht: .local/var/spec-test/report.md und report.json.
spec-test: setup
	PATH=$(BIN):$$PATH $(BIN)/pytest -q --spec

# Baut das Prüfimage und startet einen neuen Wegwerf-Container (--rm).
# Arbeitsdateien pro Lauf auf Platte; Download-/Build-Caches bleiben erhalten.
# Die Caches (go-mod, go-build, pip) teilen alle Klone mit dem Agent-
# Container: derselbe Ordner nach derselben Regel wie cache_dir in
# scripts/agent-container. Go und pip sperren bzw. ersetzen ihre Einträge
# selbst, gleichzeitige Läufe zweier Klone brauchen keine eigene Sperre.
# Danach setzt der Renderer (Host-venv) Statuszeile und Ausgabe jedes
# README-Blocks aus den Ergebnissen genau dieses Laufs, auch bei rotem
# Test oder gescheitertem Imagebau (dann überall „nicht ausgeführt“).
# Exit: der von Build oder Container, wenn ≠ 0, sonst der des Renderers.
readme-check: .venv/bin/ki-dev
readme-check: export READMECHECK_USER := $(shell id -u):$(shell id -g)
readme-check: export READMECHECK_CACHE_DIR := $(or $(XDG_CACHE_HOME),$(HOME)/.cache)/agent-container
# Schlanke Variante des Python-Images aus tool-versions.json (eine Quelle).
readme-check: export PYTHON_IMAGE := $(subst -bookworm,-slim-bookworm,$(call version,PYTHON_IMAGE))
readme-check: export GO_VERSION      := $(call version,GO_VERSION)
readme-check: export GO_SHA256_AMD64 := $(call version,GO_SHA256_AMD64)
readme-check: export GO_SHA256_ARM64 := $(call version,GO_SHA256_ARM64)
readme-check:
	@set -eu; \
	mkdir -p .local/var/readme-check; \
	mkdir -p -- "$$READMECHECK_CACHE_DIR" || { echo \
		"readme-check: Cache-Ordner $$READMECHECK_CACHE_DIR nicht anlegbar" >&2; \
		exit 1; }; \
	READMECHECK_TMP_DIR=$$(mktemp -d "$(CURDIR)/.local/var/readme-check/run-XXXXXX"); \
	export READMECHECK_TMP_DIR; \
	trap 'rm -rf -- "$$READMECHECK_TMP_DIR"' EXIT; \
	mkdir "$$READMECHECK_TMP_DIR/readme-ergebnisse"; \
	check=0; $(CHECK) build check || check=$$?; \
	if [ "$$check" -eq 0 ]; then $(IMAGE_PRUNE) >/dev/null \
		|| echo "readme-check: alte Prüfimages nicht entfernt" >&2; fi; \
	if [ "$$check" -eq 0 ]; then $(CHECK) run --rm check || check=$$?; fi; \
	render=0; $(RENDER) \
		README_RESULTS="$$READMECHECK_TMP_DIR/readme-ergebnisse" || render=$$?; \
	if [ "$$check" -ne 0 ]; then exit "$$check"; fi; \
	exit "$$render"

# Das README-Beispiel und die eigenständigen Beispiele mit echten Agenten:
# ruft Modelle auf und verbraucht Tokens. Ergebnisse und Ereignisprotokolle
# landen eingecheckt in docs/beispiele/echtlauf/; render-readme.py setzt
# daraus die Statuszeile „Mit echten Agenten ausgeführt“. Variablen einer
# umgebenden Claude-Code-Sitzung gehen nicht an das claude des Laufs.
# .venv/bin (geprüfte CLIs aus setup-agents) kommt nur nach vorn, wenn
# es noch nicht im PATH steht: Im Agent-Container steht es hinter den
# Launchern in /opt/agent-bin, die die Container-Richtlinie setzen
# (Codex ohne eigene Sandbox; bwrap braucht User-Namespaces).
# README_LIVE_TMPDIR muss in einer Docker-Dateifreigabe liegen.
README_LIVE_TMPDIR ?= $(HOME)/.local/var/cache/ki-dev/readme-live
readme-live: export README_LIVE := 1
readme-live: export README_RESULTS_DIR := $(CURDIR)/docs/beispiele/echtlauf
readme-live: export TMPDIR := $(README_LIVE_TMPDIR)
readme-live: .venv/bin/ki-dev setup-agents
	@set -eu; \
	TMPDIR=$$("$(BIN)/python" scripts/check-readme-live-tmpdir.py "$$TMPDIR"); \
	mkdir -p -- "$$TMPDIR"; \
	bash scripts/live-env.sh "$(BIN)" bash -ec \
	  'source tests/readme/lib.sh; \
	  check=0; run_readme_test tests/readme/test_9_ergebnis.sh || check=$$?; \
	  run_readme_test tests/readme/test_3_agenten.sh || check=$$?; \
	  render=0; $(RENDER) || render=$$?; \
	  if [ "$$check" -ne 0 ]; then exit "$$check"; fi; \
	  exit "$$render"'

# Setzt Statuszeilen und Auszüge in README.md, README.en.md und der
# Beispielseite. Ohne README_RESULTS aus den eingecheckten Aufnahmen in
# docs/beispiele/echtlauf/, mit README_RESULTS=DIR aus den Ergebnissen
# eines Prüflaufs (so ruft readme-check es auf).
readme-render: .venv/bin/ki-dev
	$(BIN)/python scripts/render-readme.py \
		$(if $(README_RESULTS),--write "$(README_RESULTS)")

# Abnahme der Laufergebnisse nach readme-check oder readme-live: rendert,
# zeigt den Diff und committet nach „j“ nur die READMEs und docs/beispiele/
# unter dem gepinnten Wartungsvorgang „README-Laufergebnisse“.
README_RESULT_PATHS     := README.md README.en.md docs/beispiele
README_MAINTENANCE_BEAD := ki-dev-ablauf-7xvx
readme-accept: readme-render
	@set -eu; \
	paths="$(README_RESULT_PATHS)"; \
	if git diff --quiet HEAD -- $$paths \
		&& [ -z "$$(git ls-files --others --exclude-standard -- $$paths)" ]; then \
		echo "readme-accept: keine Laufergebnisse zu übernehmen"; exit 0; fi; \
	git --no-pager diff HEAD --stat -- $$paths; \
	git ls-files --others --exclude-standard -- $$paths | sed 's/^/ neu: /'; \
	git --no-pager diff HEAD -- $$paths ':(exclude)*.jsonl'; \
	printf 'Übernehmen? [j/N] '; \
	answer=; read -r answer || true; \
	case "$$answer" in j|J) ;; \
		*) echo "readme-accept: nicht übernommen" >&2; exit 1 ;; esac; \
	git add -- $$paths; \
	git commit -q -m "README-Laufergebnisse übernommen ($(README_MAINTENANCE_BEAD))" -- $$paths; \
	git --no-pager log -1 --oneline

# Exit 1 bei Kommentaren in bd, von Hand geänderten Dateien im
# Kommentar-Journal oder offenen Einträgen; schreibt nichts.
beads-comments-lint: .venv/bin/ki-dev
	PATH=$(BIN):$$PATH $(BIN)/python -m ki_dev.beads_journal comments lint

clean:
	rm -rf .venv
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name '*.pyc' -delete
	find . -type f -name '*.pyo' -delete
