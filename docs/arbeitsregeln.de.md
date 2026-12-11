---
layout: page
title: Arbeitsregeln für Agentensitzungen
permalink: /de/policies/arbeitsregeln/
---
<!-- Generiert aus .ki-dev/leitlinien/arbeitsregeln.de.yaml mit scripts/render-guidelines.py; Änderungen dort vornehmen. -->

## Leitlinien und ihre Pflege

Bei Planung, Materialisierung, Umsetzung und Review gelten projektweit die
[Architektur- und Programmierleitlinien](programmierleitlinie.de.md)
(Struktur, Modulgrenzen, Konfiguration, gemeinsame deklarative Validierung)
und die [Technikleitlinie](technikleitlinie.de.md) (Werkzeugwahl für
Validierung mit `jsonschema` und externe Prozesse mit Plumbum).

Liefert eine Übergabe von `ki-dev -f ABLAUF` Regeltexte mit, diese direkt
anwenden, ohne die Quelldokumente erneut vollständig zu lesen. Die
Übergabe enthält die Abschnitte ihrer Rolle; Phasenschwerpunkte, die sie
nicht mitliefert (Architektur in Planung und Materialisierung,
Programmierung in Umsetzung und Review, Docstrings), stehen in den
verlinkten Seiten und werden vor Arbeiten an diesen Bereichen dort gelesen. Die Regeln gelten unabhängig
von Eltern-Abschnitten und Handoff-Schritt; Eltern-Abschnitte ergänzen
bereichsspezifische Anforderungen.

Projektweite Regeln in `.ki-dev/leitlinien/*.de.yaml` pflegen (die verlinkten
Seiten erzeugt `scripts/render-guidelines.py`), nicht in einzelnen
Aufträgen oder in AGENTS.md/CLAUDE.md duplizieren. Planung und
Materialisierung berücksichtigen insbesondere Zuständigkeiten,
Schnittstellen, Konfiguration, Datenverträge und Werkzeugwahl; Umsetzung
und Review prüfen zusätzlich die konkrete Codestruktur und
Fehlerbehandlung.

## Beads lesen

Aufgaben liegen in Beads (`bd`), nicht in Markdown-TODO-Listen. Eine
Bead-Übergabe nennt nur die ID; jede Rolle liest den Bead selbst:

```bash
bd show ID    # Bead lesen
bd ready      # verfügbare Arbeit finden
bd prime      # Beads-Kontext auffrischen
```

Schreibende Aufrufe wie `--claim` und `close` richten sich nach den
Rollenrechten des nächsten Abschnitts, nicht nach einem Beads-Block in
AGENTS.md/CLAUDE.md, den `bd init` oder `bd setup` neu eintragen können.

## Quellenverweise

Jede zitierte Quelle außerhalb der Versionierung hat einen Quellen-Bead
(Typ `quelle`, Status `pinned`, bei einer Sitzung ihre ID in
`external_ref`). Wer eine Sitzung zitiert, nennt diesen Bead: im Text
„Quellen-Bead <Kurz-ID>“, in Metadaten `bd:<Kurz-ID>#L<von>-L<bis>`.
`python -m ki_dev.source_citations --sitzung ID` liefert den Verweis.
`L<n>` ist die 1-basierte Zeile der Transkriptdatei einschließlich
Kopfzeile, nicht das Feld `position` einer Nachricht. Problemstellen
und Lösungsstellen erhalten getrennte Verweise; der Vorgang fasst sie
nur kurz zusammen, die Übergabe nennt Datei und Zeilen.
Sitzungen haben keine eigene Verweisform, weil Planungssitzungen in den
Zielstand verflacht werden und die Doku dafür keine eigene Quellenart
führen soll.

Bead-IDs stehen im selben Projekt als Kurz-ID, ein Bead aus einem anderen
Projekt immer mit voller ID. Commit-Titel nennen immer die volle ID, weil
Beads die Git-Historie darüber auswertet.

`python -m ki_dev.source_citations` prüft beim Commit und im Vorlauf auf
veraltete Formen und berechnet den Quellenbestand. Die Formen stehen nur
in `pyproject.toml`. Ein Fehlalarm ist ein Fehler im Filter und wird dort
behoben; eine Ausnahmeliste gibt es nicht.

## Manueller Handoff

Bei `ki-dev -f ABLAUF` gehen die Rollenrechte aus Übergabe und diesem
Abschnitt einem Beads-Block vor (z. B. kein `--claim`/`close` für
Umsetzer). Agenten ändern den Beads-Status (`--claim`, `close`) nie.

Aufträge und Projektdokumentation enthalten den aktuellen Stand, keine
Änderungschronik; Historie liegt in Git und `bd history`. Planer ersetzen
überholte Inhalte. Umsetzer ändern weder Auftrag noch Beads-Status. Im
ki-dev-Lauf schreibt die Finalisierung die Commitnachricht; Ergebnis und
Prüfnachweise stehen im Diff und, soweit daraus nicht ersichtlich, in der
Antwort (`feedback`).

Außerhalb von ki-dev gehören Ergebnis und Prüfnachweise
in Commit/Diff und Commitnachricht; ein fehlender Commit bleibt ausdrücklich
uncommitteter Stand.

Im ki-dev-Lauf bestimmt `[roles.NAME].beads` im Ablauf
den Beads-Zugriff. Nur Rollen mit `beads = "write"` dürfen Beads anlegen oder
ändern, und nur im Auftrag ihres Ablaufs (etwa in map, graph und materialize).
Auch diese Rollen ändern keinen Beads-Status und schreiben keine `notes`;
Rückmeldungen gehören in die Antwort (`feedback`).

Außerhalb des ki-dev-Laufs
ist die einzige Beads-Schreibausnahme
`notes` als temporäre Kurzmitteilung (höchstens 600 Zeichen, ersetzen statt
anhängen). Der nächste Handoff-Schritt ersetzt oder leert sie nach Verarbeitung;
Reviewer bilden davor ihr eigenes Urteil. Keine Fortschrittskommentare.

Vorhandene Kommentare lagert `python -m ki_dev.beads_journal comments export`
ins Beads-Journal aus. Abgeschlossen wird nur per
`python -m ki_dev.beads_journal comments mark-incorporated <ID>`, geprüft mit
`python -m ki_dev.beads_journal comments lint` (`make beads-comments-lint`).
Das Kommentar-Journal nur per Befehl ändern.

Verbindliches gehört in die Abnahmekriterien, nie in `notes`: Eine Notiz ist
nur ein Hinweis außerhalb des Laufs; ki-dev-Übergaben geben sie nicht weiter.
Kriterien sind nummeriert, und mindestens
eines beginnt mit `[error]` (Fehlerfall oder `[error] entfällt: Grund`);
sonst startet `-f implement` nicht.
Handoff-Aufträge bleiben kurz; Materialisierungsreview benennt Übergröße,
widersprüchliche Nachträge und nötige Teilung konkret.

## Sitzungsende

Ohne ausdrückliche Anweisung des Menschen weder committen noch pushen noch
Dolt-Remote synchronisieren; ausdrückliche Anweisungen des Menschen oder
Orchestrators gehen vor. Am Ende berichten: geänderte Dateien, Prüfungen,
Beads-Stand und vorgeschlagene nächste Befehle. Ist ein nötiger Sync oder
Push blockiert, den genauen Befehl und den Fehler melden.

## Python und Tests

Im ki-dev-Lauf gelten die Prüfbefehle, die die Übergabe nennt. Im
Container werden Tests mit `python -m pytest` ausgeführt. Ein fehlendes
`./.venv` im Arbeitsbaum ist dort kein Blocker.

Außerhalb von ki-dev Python immer über das Projekt-venv starten, nie
über `python`/`python3` im PATH (ein PreToolUse-Hook sperrt das nur in
Claude Code; Codex läuft ohne diese Einschränkung):

```bash
./.venv/bin/python -m pytest    # Testsuite
```

Nicht `./.venv/bin/python -m unittest discover` verwenden: Die Tests sind
pytest-Funktionen (einfache Funktionen und Hypothesis `@given`), keine
`unittest.TestCase`-Klassen; `unittest discover` findet 0 Tests und
endet mit Exit 5, ein falscher Fehlschlag ohne Bezug zu Rechten oder
Zugriff.

## Verbrauchsmessung: Sitzungsdaten sparsam untersuchen

Beim Entwickeln und Prüfen der Tokenmessung keine vollständigen
Roh-Sitzungsdateien in den Agentenkontext laden. Ein deterministischer Parser
darf die Dateien lesen, gibt aber nur gezielt ausgewählte JSON-Metadaten aus
(etwa IDs, Zeitstempel, Modell, Tokenzähler und Kontingentwerte).
Gesprächsinhalte, Prompts, Werkzeugausgaben und Zugangsdaten gehören weder in
die Ausgabe noch in Fehlerdiagnosen. Auch Debug-Ausgaben begrenzen; Kürzungen
und fehlende Messwerte ausdrücklich kennzeichnen. Keine vollständigen
Ereignis-Dumps als Abkürzung verwenden.
