---
layout: page
title: Voraussetzungen von ki-dev
---

Diese Tabelle nennt alle Voraussetzungen, von denen ein Lauf im
Ziel-Repo abhängt, und wo ki-dev sie prüft. Die Spalte „Prüfung“ nennt
die prüfende Funktion als `modul:funktion` oder „ungeprüft“ mit Grund;
ein Test hält jede genannte Funktion an den Code. Was geprüft ist, hält
den Start mit einer Meldung samt Abhilfe, bevor ein Agent aufgerufen
wird, außer die Spalte „Zeitpunkt“ nennt etwas anderes.

| Voraussetzung | Prüfung | Zeitpunkt | Abhilfe |
|---|---|---|---|
| Beads-Speicher, den bd aus dem Startordner findet | `ki_dev.handoff.setup_check:_beads_findings` | Start | Nutzt eine Rolle Beads: `bd init` im Hauptordner; sonst auch `BEADS_DIR` |
| Grenzen `lint.max-chars.FELD` für description, design, acceptance_criteria und notes in `config.yaml` | `ki_dev.ops.context.bead_limits:missing_limits` | Start, wenn eine Rolle Beads nutzt | `bd config set lint.max-chars.FELD ZAHL` |
| Fähigkeit von bd, zu lange Felder abzulehnen (Schlüssel `validation.max-chars`) | `ki_dev.handoff.setup_check:_switch_findings` | Start, wenn eine Rolle Beads nutzt | bd ab `BD_COMMIT` aus `src/ki_dev/tool-versions.json` installieren |
| Schalter `validation.max-chars: error` in `config.yaml`; Umgebung und Datenbank zählen nicht | `ki_dev.handoff.setup_check:_switch_findings` | Start, wenn eine Rolle Beads nutzt | `bd config set validation.max-chars error`; liest bd den Schalter aus `BD_VALIDATION_MAX_CHARS`, die Variable entfernen |
| Beads-Ort: bd liest den Speicher, den die Agenten bekommen (`.beads` im Hauptordner) | `ki_dev.handoff.setup_check:_location_findings` | Start, wenn eine Rolle Beads nutzt | Lauf aus dem Repo starten, dessen Hauptordner den Speicher mit dem Vorgang hat |
| Feldlänge des Vorgangs innerhalb der Grenzen | `ki_dev.handoff.setup_check:check_lengths` | Start, wenn keine Rolle Beads schreibt | Vorgang neu schneiden, nicht kürzen |
| Leitlinien: `[guidelines]` in `.ki-dev/config.toml` und die genannten Quellen | `ki_dev.handoff.setup_check:_guideline_findings` | Start, wenn eine Übergabe Leitlinien enthält | Datei oder Eintrag anlegen oder entfernen |
| Vorlauf-Tabelle `tool.ki-dev.handoff.preflight` | `ki_dev.handoff.setup_check:_preflight_findings` | Start, wenn der Ablauf den Vorlauf bindet und das Profil kein `[[tests]]` hat | Tabelle anlegen oder `[[tests]]` im Profil setzen |
| Prüfbefehle zu den Kriterien | `ki_dev.ops.context.criteria_checks:criteria_without_checks` | Erste Übergabe, als Hinweis an die Rolle; kein Halt | Befehl in `[[tests]]` oder im Kriterium nennen |
| Nachprüfung `[recheck]` im Profil | `ki_dev.runner.start_checks:missing_recheck` | Erste Übergabe, als Hinweis an die Rolle; kein Halt | `[recheck]` im Profil setzen |
| Quellen des Vorgangs (`metadata.handoff.source_refs`) | `ki_dev.handoff.start_inputs:check_sources` | Start | Datei oder Vorgang anlegen oder Verweis korrigieren |
| `recheck.stdin_file` lesbar und außerhalb der Agentenordner | `ki_dev.ops.checks.recheck:stdin_problem` | Start | Datei anlegen oder Pfad korrigieren |
| Programme der Prüfbefehle | `ki_dev.handoff.start_inputs:check_programs` | Start | Programm installieren oder Befehl korrigieren |
| Agent-Image lokal vorhanden, Docker erreichbar | `ki_dev.runner.container:check_image` | Start, mit `[container]` im Profil | Image bauen oder Docker starten |
| Image-Tag bestimmbar | `ki_dev.runner.container:agent_image` | Start, mit `[container]` ohne `image` | `container.image` oder `KI_DEV_AGENT_IMAGE` setzen |
| Launcher installiert | `ki_dev.runner.container:installed_launcher` | Start, mit `[container]` ohne eigenen Launcher | ki-dev-Laufzeit installieren oder `container.launcher` setzen |
| Mounts des Profils dem Launcher bekannt | `ki_dev.runner.container:check_mounts` | Start, mit `container.mounts` | Namen laut `agent-container mounts` setzen |
| Versionspins der Agenten-CLIs (`CLAUDE_VERSION`, `CODEX_VERSION`) | `ki_dev.adapter.executors.base:CliAdapter.send_metered_turn` | Vor jedem Agentenaufruf; der Aufruf startet nicht, der Lauf kann fortgesetzt werden | Geprüfte Version aus `src/ki_dev/tool-versions.json` installieren |
| bd-Versionsnummer (`BD_VERSION`) | ungeprüft: Alter und neuer Fork-Stand melden dieselbe Nummer; maßgeblich ist die Fähigkeit, die geprüft ist | – | bd ab `BD_COMMIT` installieren |
| `.beads/config.yaml` versioniert | ungeprüft: Ziel-Repos führen `.beads` teils unversioniert; geprüft wird der Inhalt | – | Datei versionieren, wo das Repo `.beads` führt |
| Anmeldung der Agenten-CLIs | ungeprüft: zeigt sich erst beim Aufruf, eine Probe kostete selbst einen Aufruf | – | Anmeldung laut Anbieter einrichten |
