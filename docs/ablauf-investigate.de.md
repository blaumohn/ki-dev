---
layout: page
title: Untersuchungsablauf
permalink: /de/ablauf-investigate/
---

`investigate` beantwortet Untersuchungsfragen eines Beads mit Befund und
Vorschlägen in der Antwort. Die Untersuchungsrolle liest Repo und Belege
nur, nennt genaue Fundstellen, trennt Belege von Vermutungen und korrigiert
Vorbefunde ausdrücklich. Folge-Beads schlägt sie als Text vor; sie legt
keine Beads an und startet keine Unter-Agenten.

Der Bead nennt seine Belege in `metadata.handoff.source_refs` als
nichtleere Liste von Quellenreferenzen; diese wird beiden Rollen übergeben.

Der Ablauf verwendet `write_review` aus dem gemeinsamen Review-Katalog:
Untersuchungsrolle → getrenntes Review → `finished`. Das Review prüft
Belegbezug und Vollständigkeit gegen die Abnahmekriterien. Befunde führen
über die vorhandene Korrekturschleife zurück ins Review; fehlende Quellen
oder nötige Entscheidungen gehen an den Menschen. Es gibt keine eigene
Ops-Logik und keine Git-Finalisierung.

Der Ablauf definiert für `worker` und `review` jeweils `beads = "read"`
und `worktree = "read"` unter `[roles.NAME]`. Das Profil ordnet diesen
Rollen Executoren zu; `access_profile` kann den Dateizugriff nur weiter
einschränken, keine Schreibrechte ergänzen. Unter `[container]` stehen
externe Belegordner, beispielsweise:

```toml
[container]
references = ["/pfad/zu/laufdaten", "/pfad/zu/protokollen"]
```

Sie erscheinen schreibgeschützt unter `/references/laufdaten` und
`/references/protokollen`. Verwende unterschiedliche Ordnernamen.
Fehlende Ordner weisen den Start ab. Der Arbeitsordner ist separat
eingebunden; das reine Lesen dort ist eine Rollenpflicht. Details stehen
unter [Agenten im Container](ausfuehrer.de.md#agenten-im-container).

```bash
ki-dev -f investigate start BEAD --profile untersuchung.toml
ki-dev -f investigate step BEAD investigate
ki-dev -f investigate step BEAD investigate.review investigate=ANTWORT.json
```

Die Schreibantwort enthält den vollständigen Befund samt Vorschlägen im
Feld `feedback`, auch nach Korrekturen. Dieses Feld wird dem Review
übergeben; bei `step` muss die Antwortdatei angegeben werden. Es gilt die
Phasengrenze von 2000 Zeichen, auch nach Korrekturen. Sie muss kleiner als
die Übergabegrenze `base_max_chars` sein; andernfalls wird der Ablauf beim
Laden abgelehnt. Im Lauf bleiben die Antwort und das Ergebnis in den
Laufdaten erhalten. Das Review antwortet
im gemeinsamen Review-Format mit `PASS` oder einer Befundklasse. Der Mensch
wertet das Ergebnis aus und entscheidet über vorgeschlagene Folge-Beads.
