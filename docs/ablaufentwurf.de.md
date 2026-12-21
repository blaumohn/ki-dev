---
layout: page
title: Leitlinie Ablaufentwurf
permalink: /de/policies/ablaufentwurf/
---
<!-- Generiert aus src/ki_dev/leitlinien/ablaufentwurf.de.yaml mit scripts/render-guidelines.py; Änderungen dort vornehmen. -->

## Anforderungen an einen Ablauf

Quellen nennen Abschnitte von ki-dev; „Folgerung“ markiert Abgeleitetes.

1. Tore: Prüfbefehle, dann eine prüfende Rolle (README „Der
   Agent liefert am Auftrag vorbei“).
2. Halt statt Raten bei fehlender Voraussetzung oder Mehrdeutigkeit
   (README „Der Agent probiert weiter, statt zu melden“).
3. Übergabe begrenzt: Kein Baustein wächst mit Läufen oder Daten;
   Inhalte kommen über Verweis, Auswahl oder Grenze (README
   „Kontexte wachsen, bis das Wichtige untergeht“).
4. Grenzen im Profil (`[flow_limits]`), nicht als Konstante
   (Folgerung aus README „Verbrauch ohne Verhältnis zum Ergebnis“).
5. Ablauf als Daten (technikleitlinie#ablaeufe).
6. Nichts aus dem Gerüst nachbauen (Folgerung aus paketbau).

## Paketbau

- Ein Paket aus Ablauf-TOML und seinen Ops setzt Teile des Gerüsts
  zusammen; Abhängigkeit nur Paket → Gerüst. `ops = "./NAME"`
  bindet die Ops neben der Ablaufdatei ein.
- Das Profil kalibriert den Lauf (etwa Rolle → Executor) und wird
  beim Start übergeben.
- Wiederkehrende Topologie steht einmal als Muster (`pattern`),
  jede Phase liefert nur Parameter.

## Tests von Ablauf-Paketen

Tests, die `start --runs-dir` aufrufen, setzen `XDG_DATA_HOME` auf
`tmp_path`; sonst landet ihr Laufordner in der echten Liste
`DATA/runs-dirs`.

## Prüffragen

- Wächst eine Übergabe mit Läufen oder Daten?
- Steht eine Grenze als Konstante statt im Profil?
- Baut das Paket etwas aus dem Gerüst nach?
