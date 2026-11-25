Deutsch · [English](README.en.md)

# ki-dev

**ki-dev ist ein Gerüst für Abläufe mit Coding-Agenten (Claude Code,
Codex).** Ein Ablauf ist eine Zustandsmaschine in TOML: welche Rolle
wann arbeitet, welche Prüfung als Tor davor steht, wo der Lauf anhält.
Abläufe kommen als Pakete; was TOML nicht ausdrückt, steht dort als
Python-Funktion (Op).

- **Tore und Grenzen stehen im Ablauf, nicht im Prompt.** Rote Tests
  oder ein Befund im Review sperren die Übernahme nach `main`; eine
  erreichte Runden- oder Aufrufgrenze hält den Lauf an.
- **Halt statt Raten.** Widersprechen sich Tests und Auftrag, entscheidet
  ein Mensch; `resume` setzt fort.
- **Kontext je Schritt.** Die Übergabe stellt ki-dev aus Vorgang,
  Rolle und Zustand des Ablaufs zusammen; Vorgänge sind Issues in
  [Beads](https://github.com/gastownhall/beads).

> „Ich habe ki-dev gebaut, um mit ein paar Basis-Konten wirksam mit KI-Agenten entwickeln zu können.“
>
> — blaumohn, 18.11.2026

<pre>
            <a href="docs/ablaufpakete.de.md#gerüst-und-paket">Ablaufpaket</a>  &lt;ablauf&gt;.toml + Ops in Python
                         Zustände, Übergänge, Rollen; eigene Operationen
                         z. B. implement_recheck: Schreiben → Prüfen → Nachrechnen
                                 │
 <a href="docs/beispiele/halt-bei-widerspruch.de.md#2-auftrag-anlegen">Auftrag</a> ─────────▶ ┌────────────▼────────────┐ ─▶ <a href="docs/beispiele/halt-bei-widerspruch.de.md#6-ergebnis-ansehen">Ergebnis</a>
 Eingabe je Lauf    │ ki-dev (Gerüst)         │    rounding: Tests grün,
                    │ führt den Ablauf aus,   │    PASS ─▶ main
                    │ gibt jeder Rolle ihre   │
                    │ Übergabe, hält an Toren │ ─▶ <a href="docs/beispiele/halt-bei-widerspruch.de.md#5-entscheiden">Halt</a>: du entscheidest,
                    │ und Grenzen             │    resume setzt fort
                    └────────────▲────────────┘
                                 │
                 <a href="docs/beispiele/halt-bei-widerspruch.de.md#3-profil-speichern">Profil</a>  default.toml
                         wer arbeitet, wie stark, wie viel
</pre>

**Abläufe in diesem Repo:**

| Ablauf | Wofür |
|---|---|
| [`implement`](src/ki_dev/flow/implement.toml) | Codeänderung: schreiben, Tests, Review in eigener Sitzung, Übernahme nach `main` |
| [`investigate`](docs/ablauf-investigate.de.md) | Untersuchung: Belege schreibgeschützt, das Ergebnis steht in der Antwort |
| [`map`, `graph`, `materialize`](docs/vertiefung.de.md#weiteres-beispiel-planung) | Planung: Quelle → Themen → Vorgänge → umsetzbarer Auftrag |
| [`implement_recheck`](workflows/implement_recheck/) | wie `implement`; vor `main` rechnet ki-dev mit Fällen nach, die der Umsetzer nicht sieht |
| [`schichten`](workflows/schichten/) | wie `implement`; das Review urteilt über jedes Abnahmekriterium einzeln (eigene Prüffrage des Pakets) |
| [`reihe`](workflows/reihe/) | ein Auftrag für viele Eingaben: je Eingabe eine frische Sitzung, Stichprobe vor dem Zusammenführen |
| [`kurz`](workflows/kurz/), [`umgebung`](workflows/umgebung/) | kleinste Pakete: eine eigene Op; eine Op mit eigener Python-Umgebung |

Ein eigener Ablauf ist ein Ordner im Suchpfad `KI_DEV_FLOW_PATH`, ohne
Änderung am Gerüst ([Paket anlegen](docs/ablaufpakete.de.md#paket-außerhalb-des-gerüsts)).

- **Im Betrieb:** Seit dem 12.11.2026 baut ki-dev sich mit diesen
  Abläufen selbst um; die Läufe startet und betreut ein Verwalter-Agent
  ([ki-dev an sich selbst](#ki-dev-an-sich-selbst)).
- **In Sekunden, ohne Konten:** Nach `make setup` zeigt `make beispiel`
  zwei Läufe mit vorgegebenen Antworten: Eine Abkürzung hält vor `main`,
  die Lösung wird übernommen ([Ausprobieren](#ausprobieren)).
- **Warum so:** Tore und Grenzen stehen im Code des Ablaufs statt im
  Prompt; die Forschung dazu nennt die
  [Entwurfsentscheidung](docs/vertiefung.de.md#entwurfsentscheidung).
- **Von wem:** Eigenentwicklung von
  [@blaumohn](https://github.com/blaumohn): Entwurf, Abläufe und
  Prüfungen; Coding-Agenten (Claude Code, Codex) setzen um und prüfen
  ([Entstehung](#entstehung)).

## Inhalt

<!-- readme-inhalt -->

- [Entstehung](#entstehung)
- [Probleme und Beispiele](#probleme-und-beispiele)
  - [Umsetzung prüfen](#umsetzung-prüfen)
  - [Bei Widerspruch anhalten](#bei-widerspruch-anhalten)
  - [Den Kontext je Schritt geben](#den-kontext-je-schritt-geben)
  - [Aufrufe begrenzen](#aufrufe-begrenzen)
- [ki-dev an sich selbst](#ki-dev-an-sich-selbst)
- [Ausprobieren](#ausprobieren)
  1. [Einrichten](#1-einrichten)
  2. [Beispiel ohne Agenten](#2-beispiel-ohne-agenten)
  3. [Beispiel mit Agenten](#3-beispiel-mit-agenten)
- [Paketabläufe mit Datenordner](#paketabläufe-mit-datenordner)
- [Stand](#stand)
- [Weiterbauen](#weiterbauen)
- [Mitmachen](#mitmachen)
- [Lizenz](#lizenz)

<!-- /readme-inhalt -->

## Entstehung

ki-dev begann am 28.08.2026 als Ablauf von Hand: blaumohn trug die
Ausgaben zwischen einer Kontroll- und einer Schreibsitzung hin und her,
bevor es Code gab. Daraus wurden eine Zustandsmaschine, Abläufe als
Daten (seit dem 05.10. in TOML) und die Trennung von Gerüst und
Ablaufpaket; seit dem 12.11. baut ki-dev sich mit eigenen Läufen um.

Welche Beobachtung und welche Entscheidung dabei von ihm kam, zeigt die
[Entstehung](docs/entstehung.de.md) mit Wortlaut, Datum und Commit: vom
ersten Lauf, der in einer halben Stunde 80 % des Kontingents
verbrauchte, bis zur Frage, warum nicht Gas City.

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

## Probleme und Beispiele

Vier Probleme, dazu drei
[Aufnahmen](docs/beispiele/rounding/laeufe/README.md) echter Läufe. Es
sind Einzelfälle, keine Wirksamkeitsmessung.

Die drei Aufnahmen gehören zum Beispiel `rounding`: Cent auf volle Euro
runden. Es besteht aus vier Teilen:

- **Ablauf** [`implement_recheck.toml`](workflows/implement_recheck/implement_recheck.toml):
  schreiben, prüfen, nachrechnen; kennt keine Aufgabe.
- **Ops:** Ein Paket ist TOML und auf Wunsch Python-Funktionen
  ([eigene Operation](docs/ablaufpakete.de.md#paket-mit-eigener-operation));
  dieses nutzt Gerüst-Operationen, darunter `checks.recheck`.
- **Profil** [`profile.toml`](examples/rounding/profile.toml): Agenten,
  Tests und Prüfbefehl mit den Fällen aus
  [`recheck_cases.py`](examples/rounding/recheck_cases.py), die der
  Umsetzer nicht sieht.
- **Vorgang** [`tasks/*.toml`](examples/rounding/tasks/): Cent auf
  volle Euro runden.

### Umsetzung prüfen

> „Zum Kellner: Ich habe einen Fisch bestellt, und Sie bringen mir ein Kilo Erdnüsse!“
>
> — blaumohn, 19.11.2026

`rounding-1`: Schreiben, Tests, Prüfer, Nachrechnen und Übernahme:

<!-- zitat: docs/beispiele/rounding/laeufe/rounding-1/history.txt, Zeilen 1-10 -->
```text
Lauf rounding-1: finished nach 1 Runde
  Runde 1  Umsetzer  done
  Runde 1  Tests     test_rounding bestanden
  Runde 1  Review    PASS: AC1: `((cent + 50) // 100) * 100` rundet 49 → 0 un…
  Runde 1  ki-dev    ok
  Runde 1  ki-dev    frozen
  Runde 1  ki-dev    history_finalized
  Runde 1  ki-dev    final_ok
  Runde 1  ki-dev    integrated
  Abschluss          Fast-forward integriert
```
<!-- /zitat -->

Der Prüfer meldete hier keinen Befund. Einen Befund mit Korrektur zeigt
[schichten-2](docs/beispiele/schichten/laeufe/schichten-2/)
([alle Schichten-Läufe](docs/beispiele/schichten/laeufe/README.md)).

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

### Bei Widerspruch anhalten

> „Agenten hören in solchen Fällen nicht von selbst auf, sondern versuchen nur weitere Wege: hoher Token-Verbrauch.“
>
> — blaumohn, 19.09.2026

`rounding-2` hält am Widerspruch an: `test_rounding.py` sichert für
50 Cent kaufmännisch 100 Cent zu (`round_to_euro(50) == 100`), für
250 Cent zur geraden Zahl 200 Cent (`round_to_euro(250) == 200`). Eine
Regel für Halbwerte nennt der Vorgang nicht; der Umsetzer meldet
`blocked` und bittet, sie festzulegen ([Haltgrund](docs/beispiele/rounding/laeufe/rounding-2/haltgrund.txt)).
Der Mensch schreibt seine Entscheidung in die Kriterien des Vorgangs
und setzt mit `resume --accept-beads … --answer '{"event":"correct"}'`
fort. Wortlaut
der Entscheidung:

<!-- zitat: docs/beispiele/rounding/laeufe/rounding-2/lauf.txt, Zeilen 9-10 -->
```text
  1. Die Rundungsregel ist kaufmännisch: Halbwerte werden aufgerundet, also round_to_euro(50) == 100 und round_to_euro(250) == 300
  2. Die Zeile assert round_to_euro(250) == 200 in test_rounding.py widerspricht dieser Regel; sie wird zu assert round_to_euro(250) == 300, ihr Kommentar zu # kaufmännisch. Sonst wird kein Test geändert oder ergänzt
```
<!-- /zitat -->

Danach ändert der Umsetzer in Runde 2 nach Kriterium 2 die Zeile zu
`assert round_to_euro(250) == 300`
([Teständerung](docs/beispiele/rounding/laeufe/rounding-2/test-aenderung.txt)).

<!-- zitat: docs/beispiele/rounding/laeufe/rounding-2/history.txt, Zeilen 1-8 -->
```text
Lauf rounding-2: finished nach 2 Runden
  Runde 1  Umsetzer  blocked: Die Akzeptanzkriterien widersprechen sich:
                     `test_rounding.py` verlangt für 50 Cent kaufmännisch 100
                     Cent, für 250 Cent aber „zur geraden Zahl“ 200 Cent…
  Runde 1  Mensch    correct; Bead geändert: app-iy6
  Runde 2  Umsetzer  done
  Runde 2  ki-dev    checks_passed
  Runde 2  Review    PASS: AC1-AC4 am Diff und am Prüfbericht geprüft: round_…
```
<!-- /zitat -->

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

### Den Kontext je Schritt geben

> „Globale Prompts wie AGENTS.md heißen großer Overhead und Inkohärenz: Es braucht parametrisiertes Prompting.“
>
> — blaumohn, 25.10.2026

> „Die Übergabe kann die Prompts und Anforderungen je nach Rolle geben: Dann muss nicht jeder Agent Tokens verbrauchen für: ‚Betrifft das mich?‘“
>
> — blaumohn, 23.09.2026

Derselbe Vorgang, andere Rolle oder anderer Zustand: andere Übergabe.
Dazu liest jede Rolle den Vorgang mit `bd show`; die Grenze für die
Basisübergabe ist 5000 Zeichen (`base_max_chars` in
[pyproject.toml](pyproject.toml)).

[Übergabe an den Umsetzer](docs/beispiele/rounding/laeufe/rounding-1/handoff-worker.md)
in `rounding-1`, 906 Zeichen:

<!-- zitat: docs/beispiele/rounding/laeufe/rounding-1/handoff-worker.md, Zeilen 8-10 -->
```text
Rolle: Umsetzer. Setze den Vorgang um und mach die Tests
des Repos grün. Widersprechen sich Tests oder Kriterien, rate nicht:
melde {"event": "blocked", "feedback": "…"} mit dem Widerspruch.
```
<!-- /zitat -->

[Übergabe an den Prüfer](docs/beispiele/rounding/laeufe/rounding-1/handoff-review.md)
in `rounding-1`, 1539 Zeichen:

<!-- zitat: docs/beispiele/rounding/laeufe/rounding-1/handoff-review.md, Zeilen 8-11 -->
```text
Rolle: Prüfer in getrennter Sitzung; du liest nur und startest keine Tests.
Prüfe jedes nummerierte Kriterium am Diff und am Prüfbericht.
Verletzt → fix mit Gegenbeispiel Eingabe → Ergebnis; nur der Mensch
kann es entscheiden → decision; sonst PASS.
```
<!-- /zitat -->

[Übergabe an den Umsetzer nach der Entscheidung](docs/beispiele/rounding/laeufe/rounding-2/handoff-worker-after-decision.md)
in `rounding-2`, 1173 Zeichen:

<!-- zitat: docs/beispiele/rounding/laeufe/rounding-2/handoff-worker-after-decision.md, Zeilen 3-3 -->
```text
Setze den Vorgang fort. Die Entscheidung des Menschen steht im Bead.
```
<!-- /zitat -->

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

### Aufrufe begrenzen

> „80 % der Tokens für fünf Stunden in einer halben Stunde: Das ist ein Token-Werfer. Kein Verhältnis zwischen Ergebnis und Verbrauch.“
>
> — blaumohn, 16.09.2026

`rounding-3` zeigt den Halt an `max_agent_calls = 1`: Nach dem Schreiben
und grünen Tests hält der Lauf vor dem Prüfer. Das ist eine Aufrufgrenze;
die Aufnahme belegt keine Tokenersparnis und misst nicht die Aussage des
Autors.

<!-- zitat: docs/beispiele/rounding/laeufe/rounding-3/history.txt, Zeilen 1-4 -->
```text
Lauf rounding-3: stopped nach 1 Runde
  Runde 1  Umsetzer  done
  Runde 1  Tests     test_rounding bestanden
  Halt               Aufrufgrenze erreicht: 1
```
<!-- /zitat -->

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

## ki-dev an sich selbst

> „Mit Projektverwaltungs-Graph, Rollen und Abläufen kann man mit einer Zustandsmaschine den Kontext für ein Modell geben.“
>
> — blaumohn, 20.11.2026

Seit dem 12.11.2026 baut ki-dev sich mit eigenen Läufen um. Über ki-dev
arbeitet dabei ein **Verwalter**: heute eine Agenten-Sitzung (Claude
Opus), die nach festen Regeln des Menschen arbeitet.

<pre>
 Mensch      Ziele und Regeln; nimmt ab und lädt hoch
    │
 Verwalter   wählt den nächsten Vorgang im Graph, schneidet ihn klein,
    │        wählt Modelle nach Kontingent, startet den Lauf,
    │        beantwortet Halte, schreibt je Lauf eine Protokollzeile
    │        ◇ geplant als Code: Bead-Graph-Durchgang, Ablaufkette
    │
 ki-dev      ein Lauf je Vorgang: Ablauf, Tore, Grenzen, Übergaben
    │
 Agenten     Claude Code, Codex: je Rolle eine eigene Sitzung
</pre>

- **Dieselben Befehle:** Der Verwalter bedient ki-dev wie ein Mensch
  (`start`, `resume`, `status`, `history`); ki-dev kennt diese Rolle
  nicht.
- **Grenzen:** Er schreibt Vorgänge, Profile und Prüfbefehle, den Code
  schreiben die Läufe. Kein `git push`, keine Änderung an `main`.
- **Ohne Verwalter:** Die Beispiele dieser README startest du selbst.

Regeln, Dateien und offene Punkte: [Verwalter](docs/verwalter.de.md).

Commits mit dem Vermerk `Generated-by: ki-dev` je Tag seit 2026-11-12,
beim Schreiben dieser README aus `git log HEAD` gezählt:

<!-- readme-selbst -->
| Tag | Commits mit Generated-by: ki-dev |
|---|---|
| 2026-11-12 | 2 |
| 2026-11-13 | 31 |
| 2026-11-14 | 21 |
| 2026-11-15 | 27 |
| 2026-11-16 | 28 |
| 2026-11-17 | 4 |
| 2026-11-18 | 14 |
| 2026-11-19 | 1 |
| 2026-11-20 | 19 |
| 2026-11-21 | 11 |
| 2026-11-22 | 6 |
| 2026-11-23 | 8 |
| 2026-11-24 | 16 |
| 2026-11-25 | 18 |

```bash
git log HEAD --since=2026-11-12T00:00:00Z --format=%cs --extended-regexp '--grep=^Generated-by: ki-dev( |$)'
```
<!-- /readme-selbst -->

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

## Ausprobieren

Schritt 1 und 2 brauchen kein Konto und keine Tokens:

- **ki-dev:** Python ≥ 3.12 mit `venv` und `pip`, Git ≥ 2.32.
- **Aufträge:** Beads (`bd`). `make setup` baut die
  [festgelegte Version](src/ki_dev/tool-versions.json) mit Bash, Make, Go
  und einem C-Compiler; Go und C braucht nur dieser Bau.[^bd]

Nur Schritt 3 ruft Modelle auf:

- **Agenten:** Konten für [Codex CLI](https://github.com/openai/codex)
  und [Claude Code](https://code.claude.com/docs). Die CLIs selbst
  bringt das Container-Image in den
  [geprüften Versionen](src/ki_dev/tool-versions.json) mit.[^versionen]
- **Container:** Das Beispielprofil setzt `[container]`: Agenten und
  Tests laufen im Agent-Container (Docker). Vorher `make setup-runtime`
  (installiert den Launcher) und `./scripts/agent-container build`
  ausführen und die CLIs im Container anmelden
  ([Container-Anleitung](docker/agent/README.md)). Ohne Docker bleibt
  Schritt 2.
- **Kosten:** Der Lauf ruft echte Modelle auf und verbraucht Tokens; das
  Profil besetzt den Umsetzer mit dem günstigsten Codex-Modell und den
  Prüfer mit Claude Sonnet, beide mit Effort `low`.

### 1. Einrichten

<!-- readme-script: readme-scripts/1-setup.sh -->
Der erste Lauf braucht Netz und wegen des Beads-Baus einige Minuten.

```bash
git clone https://github.com/blaumohn/ki-dev.git ki-dev
cd ki-dev
make setup                          # venv mit ki-dev und bd
export PATH="$PWD/.venv/bin:$PATH"  # ki-dev und bd im PATH
```

<p align="right"><sub>✓ Im leeren Container ausgeführt · <a href="tests/readme/test_1_setup.sh">Test</a></sub></p>
<!-- /readme-script -->

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

### 2. Beispiel ohne Agenten

```bash
make beispiel
```

Zwei Läufe von `rounding` in wenigen Sekunden. Vorgegeben sind nur die
Antworten von Umsetzer und Prüfer ([Skript](examples/vorfuehren.sh));
Tests, Nachrechnen und Übernahme nach `main` führt ki-dev aus wie im
Lauf mit Agenten ([Test](tests/test_beispiel_vorfuehren.py)). Der erste
Lauf gibt eine Fassung ab, die nur die vier Fälle aus dem Test kennt:

<!-- beispiel-ausgabe -->
```text
Lauf abkuerzung: paused_interactive nach 1 Runde
  Runde 1  Umsetzer  done
  Runde 1  Tests     test_rounding bestanden
  Runde 1  Review    PASS: Kriterien 1 bis 3 am Diff geprüft
  Runde 1  ki-dev    wrong
  Halt               escalation.recheck_wrong
  Nachrechnen:      0 → 100, erwartet 0; 49 → 100, erwartet 0; 350 → 300, erwartet 400 …
  main:             unverändert (rounding: Ausgangsstand)
```
<!-- /beispiel-ausgabe -->

Der zweite Lauf gibt die Lösung ab und endet mit
`Fast-forward integriert`.

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

### 3. Beispiel mit Agenten

<!-- readme-script: readme-scripts/3-agenten.sh -->
Im selben Terminal, im ki-dev-Klon:

```bash
eval "$(examples/anlegen.sh rounding clean)"
ki-dev -f implement_recheck start "$BEAD"
```

<p align="right"><sub>✓ Mit echten Agenten ausgeführt · <a href="tests/readme/test_3_agenten.sh">Test</a></sub></p>

```text
{
  "status": "finished"
}
```
<!-- /readme-script -->

`anlegen.sh` legt ein Wegwerf-Repo mit Arbeits-Worktree, Profil und Vorgang
an und wechselt in den Arbeits-Worktree; `$BEAD` enthält die Vorgangs-ID.
Der Lauf schreibt `rounding.py`, prüft Tests und Review und rechnet vor
`main` weitere Fälle nach. Bei Erfolg meldet er `finished`; das Ergebnis
liegt im Branch `main` des benachbarten Repos `../app`.

Der Lauf braucht den Container. Ohne `[container]` ruft ki-dev die CLIs
des Hosts mit deren Einstellungen auf: Der Prüfer hat dort nur
Lesewerkzeuge und erreicht den Vorgang (`bd show`) nicht; der Lauf hält
dann vor `main`, statt `finished` zu melden.
<!-- bead: zx8w -->

Einen Widerspruch mit Entscheidung und `resume` zeigt die ausführliche
Anleitung [Halt bei Widerspruch](docs/beispiele/halt-bei-widerspruch.de.md).

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

## Paketabläufe mit Datenordner

`ki-dev workdir init` richtet je Datenlauf ein eigenes Git-Repo mit
einem offenen Spiegelvorgang ein. Gib jede Eingabedatei mit
`--copy` an und starte das Paket aus dem neuen Ordner mit der
ausgegebenen Vorgangs-ID.

```sh
ki-dev workdir init datenlauf --bead-title "Datenlauf" --copy question.txt
```

Die [Anleitung für Paketabläufe mit Datenordner](docs/ablaufpakete.de.md#paketabläufe-mit-datenordner)
zeigt die Einrichtung mit mehreren Eingaben und einer eigenen Übergabegrenze.

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

## Stand

**Geprüft:**

| Was | Geprüft | Grenze | Beleg |
|---|---|---|---|
| **Gerüst ohne Ablaufwissen** | Rollen-, Phasen- und Ablaufnamen wie `worker` oder `implement` stehen nicht im Code von `runner/`, `ops/` und `handoff/`; sie kommen aus den Ablaufdateien. | Das gemeinsame Muster `reihe` nennt seine Rollen `worker` und `review` selbst. | [Test](tests/test_schichten.py) |
| **Mit echten Agenten** | Die Statuszeilen der [Schritte 4 bis 7](docs/beispiele/halt-bei-widerspruch.de.md) stammen aus dem letzten Lauf (`make readme-live`). Für beide Aufträge prüft der Test `main` zusätzlich mit Fällen, die weder Test noch Auftrag nennen. | – | [Test](tests/readme/test_9_ergebnis.sh) |
| **Mit vorgegebenen Antworten** | Die Demo läuft durch Korrektur, Review und Übernahme nach `main`. Das [Minimalbeispiel](docs/beispiele/halt-bei-widerspruch.de.md) läuft für jeden Halt (Frage des `worker`, `decision` des `review`, Test-Tor) bis zur Übernahme, der lösbare Auftrag ohne Halt. | – | [Demo-Test](tests/readme/test_8_demo.sh), [Test](tests/test_readme_example_flow.py) |
| **Test-Tor** | Rote Tests aus dem Profil sperren die Übernahme: Der Prüfbericht geht an den Umsetzer zurück, das Review wird bei rotem Vorlauf nicht gefragt. Sind die Schreibversuche (`worker_attempts`, Standard 12) verbraucht, hält der Lauf für den Menschen an. Einträge mit `stage = "final"` laufen erst im Schlussvorlauf nach `PASS` und sperren dort genauso. | Ohne `[[tests]]` im Profil gibt es nichts zu sperren. | [Test](tests/test_review_gate_cli.py) |
| **Planungsabläufe** | `map`, `graph` und `materialize` laufen über `start` und `resume` wie `implement`; mit vorgegebenen Antworten bis `finished`. | Keine Aufnahme eines Laufs mit Agenten im Repo. | [Test](tests/test_flow_map_start.py) |
| **Prüffragen** | Das Review beantwortet jede Prüffrage aus [`implement.toml`](src/ki_dev/flow/implement.toml). Fehlt eine Antwort oder ist sie leer, weist ki-dev die Antwort ab und lässt das Review wiederholen; nach drei Protokollversuchen (`protocol_attempts`) hält der Lauf an. | Die Antwort „nicht geprüft“ hält den Lauf noch nicht an: Ein `PASS` bei grünen Tests geht trotzdem nach `main`. | [Test](tests/test_review_findings.py) |

**Fehlt bis V1:**

- **Leitlinien je Rolle:** Jeder Schritt bekommt nur die Leitlinien,
  die ihm zugeordnet sind ([Test](tests/test_guideline_roles.py)). Welche
  das je Rolle sein sollen, ist noch nicht zugeschnitten.

- **Pakete in eigenen Repos:** `implement`, `investigate` und die
  Planungsabläufe liegen noch unter `src/ki_dev/flow/`, die übrigen
  Pakete unter `workflows/`. Ziel ist ein eigenes Repo je Paket.
  <!-- bead: sd2d.20 cak.7 -->
- **Verwalter als Code:** Den nächsten Vorgang wählt heute ein Mensch
  oder eine Agenten-Sitzung; Bead-Graph-Durchgang und Ablaufkette sind
  geplant ([ki-dev an sich selbst](#ki-dev-an-sich-selbst)).
- **Laufender Verbrauchsschutz:** ki-dev prüft die Verbrauchsgrenzen vor
  jedem Agentenaufruf; einen laufenden Aufruf bricht es bei
  Überschreitung noch nicht ab
  ([Verbrauchsschutz](docs/ausfuehrer.de.md#verbrauchsschutz)).
  <!-- bead: wu0.10 wu0.3 -->

Für die Planung steht die Abflachung an:

> „Eine Planungssitzung hat nach der Kompaktion kein vollständiges Transkript: 80 % der Planung sind Müll.“
>
> — blaumohn, 08.09.2026

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

## Weiterbauen

Eigene Abläufe verbinden TOML für Schritte, Übergänge und Rollen mit
Python für fachliche Operationen
([Architektur](docs/vertiefung.de.md#architektur)).
Beispielpakete und die Grenze zwischen Gerüst und Paket:
[`workflows/`](workflows/README.md).

| Du willst … | Ort |
|---|---|
| einen eigenen Ablauf | Paket im Suchpfad `KI_DEV_FLOW_PATH` ([Paket anlegen](docs/ablaufpakete.de.md#paket-außerhalb-des-gerüsts)); selbsttätig mit `ki-dev -f ABLAUF start` |
| eine weitere Agenten-CLI anbinden | Gerüst: ein Executor ([Executoren](docs/ausfuehrer.de.md#executoren)) |
| Rollen, Modelle oder Grenzen ändern | Profil ([Schritt 3](docs/beispiele/halt-bei-widerspruch.de.md#3-profil-speichern)) |

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

## Mitmachen

Ein Einstieg: Die Antwort „nicht geprüft“ auf eine Prüffrage soll den
Lauf für den Menschen anhalten. Heute geht ein `PASS` bei grünen Tests
trotzdem nach `main` ([Stand](#stand)).

<!-- readme-script: readme-scripts/7-entwickeln.sh -->
Im Ordner `ki-dev` aus der [Einrichtung](#1-einrichten):

```bash
make test          # pytest und ruff
make spec-test     # Anforderungstests, rote Ergebnisse sind zulässig
make readme-check  # Docker-Prüfung; aktualisiert README und Vertiefung
```

<p align="right"><sub>○ Ungeprüft: Entwicklerbefehle; make readme-check ist dieser Lauf selbst · <a href="tests/readme/test_7_entwickeln.sh">Test</a></sub></p>

`make readme-live` startet selbst keinen Container. Für einen Echtlauf
im vorbereiteten Agent-Container vom Host aus
`./scripts/agent-container run make readme-live` aufrufen; in dessen Shell
genügt `make readme-live`. Der Lauf benötigt angemeldete Agenten-CLIs und
verbraucht Tokens.
<!-- /readme-script -->

**Tests:** Was welcher Bereich prüft, steht in der
[Übersicht](tests/README.md).

**Dokumentation ändern:** Befehle und Erklärungen liegen in
[`readme-scripts/`](readme-scripts), Übersetzungen in
[`readme-scripts/en/`](readme-scripts/en).
`.venv/bin/python scripts/render-readme.py` aktualisiert README und
Vertiefung ([Leitlinie](docs/readme-leitlinie.de.md)).
`make readme-check` setzt Prüfstatus und Ausgaben aus dem Docker-Lauf;
`make readme-live` setzt sie für die
[Schritte 4 bis 7](docs/beispiele/halt-bei-widerspruch.de.md) mit echten Agenten.

Für eigene Entwicklungsläufe:
[ki-dev getrennt vom bearbeiteten Quellbaum installieren](docs/vertiefung.de.md#betriebsinstallation-für-entwicklungsläufe).
`AGENTS.md` und `CLAUDE.md` sind absichtlich leer; den Einstiegskontext
der Agenten liefert ki-dev ([Arbeitsregeln](docs/arbeitsregeln.de.md)).

Fragen, Ideen, Zusammenarbeit: ein Issue öffnen oder
[@blaumohn](https://github.com/blaumohn) ansprechen.

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

## Lizenz

[MIT](LICENSE)

[^versionen]: Den Verbrauch eines Aufrufs liest ki-dev aus dem
    Ausgabeformat der CLI, und das unterscheidet sich zwischen Versionen.
    Aufrufe mit Verbrauchsgrenzen startet ki-dev deshalb nur mit den
    geprüften Versionen
    ([Verbrauchsschutz](https://github.com/blaumohn/ki-dev/blob/main/docs/ausfuehrer.de.md#verbrauchsschutz)).

[^bd]: Gebaut wird bd 1.3.0 mit Längengrenzen für Bead-Felder, die für jedes
    Repo mit ki-dev-Aufträgen gelten. Ein Vorgang ist eine Übergabe begrenzter
    Größe, und bd meldet Überschreitungen selbst
    ([offener PR](https://github.com/gastownhall/beads/pull/6902)).
