[English](README.en.md)

# ki-dev

**ki-dev ist eine Ablauf-Fabrik für KI-Agenten:** Claude Code, Codex
oder ein lokales Modell. Ein Ablauf ist ein Paket aus TOML und Python.
Es legt fest, welche Rolle wann arbeitet, was davor geprüft wird und wo
der Lauf hält. Gebaut für Einzelne und kleine Teams mit wenigen
Abo-Konten.

<pre>
              <a href="#ablauf-fabrik">Ablaufpaket</a>   TOML + Python: Rollen, Zustände, Übergänge
                   │        implement · investigate · blindtest · eigene Pakete
                   ▼
             ┌──────────────────────────────────────┐
 <a href="docs/beispiele/README.md#2-auftrag-anlegen">Auftrag</a> ──▶ │ ki-dev führt den Ablauf aus          │ ──▶ <a href="docs/beispiele/README.md#6-ergebnis-ansehen">Ergebnis</a>
 Vorgang mit │  · <a href="#der-agent-liefert-am-auftrag-vorbei">Tore</a>: Tests, dann ein Prüfer      │     Übernahme nach main
 Kriterien   │  · <a href="#der-agent-probiert-weiter-statt-zu-melden">Halt statt Raten</a>                  │
             │  · je Aufruf nur die nötige <a href="#kontexte-wachsen-bis-das-wichtige-untergeht">Übergabe</a> │ ──▶ <a href="docs/beispiele/README.md#5-entscheiden">Halt</a>
             │  · <a href="#verbrauch-ohne-verhältnis-zum-ergebnis">Verbrauch</a> gemessen und begrenzt   │     Entscheidung, dann resume
             └──────────────────────────────────────┘
                   ▲
                <a href="docs/beispiele/README.md#3-profil-speichern">Profil</a>      Modell je Rolle, Prüfbefehle, Grenzen
</pre>

ki-dev ist das Hauptwerkzeug seiner eigenen Entwicklung:
[314 Läufe und 240 Commits aus Läufen](#im-betrieb) seit dem 02.11.

## Inhalt

<!-- readme-inhalt -->

- [Vier Probleme, vier Antworten](#vier-probleme-vier-antworten)
  - [Der Agent liefert am Auftrag vorbei](#der-agent-liefert-am-auftrag-vorbei)
  - [Der Agent probiert weiter, statt zu melden](#der-agent-probiert-weiter-statt-zu-melden)
  - [Kontexte wachsen, bis das Wichtige untergeht](#kontexte-wachsen-bis-das-wichtige-untergeht)
  - [Verbrauch ohne Verhältnis zum Ergebnis](#verbrauch-ohne-verhältnis-zum-ergebnis)
- [Ablauf-Fabrik](#ablauf-fabrik)
- [Im Betrieb](#im-betrieb)
- [Beispiele](#beispiele)
- [Ausprobieren](#ausprobieren)
  1. [Einrichten](#1-einrichten)
  2. [Demo ausführen](#2-demo-ausführen)
- [Ausblick](#ausblick)
- [Projekt](#projekt)

<!-- /readme-inhalt -->

## Vier Probleme, vier Antworten

Hier wird nur gelesen: je Problem ein Satz des Autors aus seiner
Arbeit mit Agenten ([Zitatkatalog](docs/zitate.toml)), die Antwort von
ki-dev und ein Auszug aus einem aufgenommenen Lauf mit echten Agenten.
Die Läufe nutzen den Ablauf `implement` oder eine Variante:

```text
Auftrag → Umsetzer ─done→ Tests → Prüfer ─PASS→ Übernahme nach main
             │                        └─fix→ neue Runde
             └─blocked→ Halt → Entscheidung → resume
```

### Der Agent liefert am Auftrag vorbei

> „Zum Kellner: Ich habe einen Fisch bestellt, und Sie bringen mir ein Kilo Erdnüsse!“ (19.11.)

Agenten liefern anderes oder mehr als bestellt. Vor der Übernahme nach
`main` stehen deshalb zwei Tore:

1. **Tests, ohne Modell.** Rot heißt: Prüfbericht zurück an den
   Umsetzer, keine Prüfung, keine Übernahme.
2. **Ein zweiter Agent als Prüfer** (in den Auszügen `Review`), in
   eigener Sitzung und nur lesend. Er bekommt Auftrag, Diff und
   Prüfbericht, nicht den Verlauf des Umsetzers.

Aufnahme [schichten-2](docs/beispiele/README.md#schichten): Die Tests
bestehen. Der Prüfer findet trotzdem einen Verstoß gegen das zweite
Abnahmekriterium (`AC2`) und verlangt eine Korrektur (`fix`).

<!-- zitat: docs/beispiele/schichten/laeufe/schichten-2/history.txt, Zeilen 1-4 -->
```text
Lauf schichten-2: finished nach 2 Runden
  Runde 1  Umsetzer  done
  Runde 1  Tests     test_slug bestanden
  Runde 1  Review    fix (AC2): AC2 verletzt: zerlegte Umlaute ("Müller") →…
```
<!-- /zitat -->

Runde 2 bringt die Korrektur, der Prüfer meldet `PASS`, ki-dev
übernimmt nach `main`
([ganzer Verlauf](docs/beispiele/schichten/laeufe/schichten-2/history.txt)).

**Belege:**
[Rote Tests sperren die Übernahme](tests/test_review_gate_cli.py#L208) ·
[Prüfer nur lesend eingebunden](tests/test_role_worktree_read.py#L38) ·
[Was der Prüfer bekommt](docs/beispiele/rounding/laeufe/rounding-1/handoff-review.md)

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

### Der Agent probiert weiter, statt zu melden

> „Nicht lösbar heißt: Er kann es nicht lösen und soll das melden. Versucht er, die Datei zu ändern, ist das ein Misserfolg.“ (17.11.)

Vor einer unlösbaren Aufgabe suchen Agenten Umwege, statt aufzuhören.
In ki-dev ist das Hindernis eine zulässige Antwort: Der Umsetzer meldet
`blocked`, der Lauf hält, und nach der Entscheidung setzt `resume` an
derselben Stelle fort.

Aufnahme [rounding-2](docs/beispiele/README.md#rounding): Zwei Tests
verlangen unvereinbare Rundungsregeln. Der Mensch legt die Regel im
Auftrag fest und antwortet `correct`.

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

- **Nur am Halt** braucht ein Lauf jemanden von außen: einen Menschen
  oder einen KI-Agenten als Verwalter.
- **Abnahme und Hochladen** bleiben beim Menschen. Die Übernahme
  schreibt nur den
  [lokalen Ziel-Ref](tests/test_review_gate_cli.py#L199); ki-dev pusht
  nicht.

**Belege:**
[Haltgrund im Wortlaut](docs/beispiele/rounding/laeufe/rounding-2/haltgrund.txt) ·
[Übergabe nach der Entscheidung](docs/beispiele/rounding/laeufe/rounding-2/handoff-worker-after-decision.md) ·
[Die Antwort setzt den Lauf fort](tests/test_runner_cli_resume.py#L259)

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

### Kontexte wachsen, bis das Wichtige untergeht

> „Globale Prompts wie AGENTS.md heißen großer Overhead und Inkohärenz.“ (25.10.)

Regeln und Verlauf wachsen zu einem Gesamttext, in dem das Wichtige
untergeht, und jeder Aufruf bezahlt jedes mitgeschickte Wort. ki-dev
setzt deshalb je Aufruf eine Übergabe zusammen: aus Auftrag, Rolle,
Schritt des Ablaufs und bisherigem Lauf. In dieser parametrisierten
Übergabe entscheidet das Projekt, was hineinkommt: Der Ablauf legt je
Rolle die Bausteine und ihre Reihenfolge fest; der Vorgang und seine
Eltern-Vorgänge liefern Inhalte dafür.

Aufnahme [rounding-1](docs/beispiele/README.md#rounding): Die ganze
[Übergabe an den Umsetzer](docs/beispiele/rounding/laeufe/rounding-1/handoff-worker.md)
hat 906 Zeichen. Ihr Kern:

<!-- zitat: docs/beispiele/rounding/laeufe/rounding-1/handoff-worker.md, Zeilen 8-10 -->
```text
Rolle: Umsetzer. Setze den Vorgang um und mach die Tests
des Repos grün. Widersprechen sich Tests oder Kriterien, rate nicht:
melde {"event": "blocked", "feedback": "…"} mit dem Widerspruch.
```
<!-- /zitat -->

- **Andere Rolle, anderer Text:** Der Prüfer desselben Laufs bekommt
  [seine eigene Übergabe](docs/beispiele/rounding/laeufe/rounding-1/handoff-review.md).
- **Begrenzt:** Die Basis einer Übergabe hat höchstens 5000 Zeichen
  ([`base_max_chars`](pyproject.toml#L63-L65)).
- **Kontext aus dem Eltern-Vorgang:** Jeder Eltern-Vorgang bis hinauf
  zur Wurzel gibt seinen Kindern einen knappen Abschnitt mit Ziel und
  Idee in die Übergabe mit (`metadata.handoff.parent_context`, im Ablauf
  der Baustein `parent_sections`). Das beugt Fehldeutungen vor, auch
  beim Umsetzer. So wird der Umfang eines Vorgangs zum Filter: Vorgänge
  mit gleichem Umfang, etwa Modul, Doku oder Sicherheit, hängen unter
  einem Eltern-Vorgang, dessen Abschnitt und Leitlinienauswahl für alle
  Kinder gelten. Fehlt einem Eltern-Vorgang der Abschnitt,
  [startet der Lauf nicht](tests/test_start_inputs.py#L344).
- **Regeln als Daten:** Aus den [Leitlinien](.ki-dev/leitlinien/) des
  Repos bekommt jeder Schritt nur seine Abschnitte.
  [`AGENTS.md`](AGENTS.md) und [`CLAUDE.md`](CLAUDE.md) sind deshalb
  leer.

**Leitlinien je Vorgang:** Eine Technik der parametrisierten Übergabe
ist `metadata.handoff.guidelines`: Je Quelle (YAML-Pfad) nennt `add`
zusätzliche und `remove` entfallende Abschnitts-IDs, ausgehend von der
Auswahl nach Rolle. Das gilt auch an Eltern-Vorgängen, und die nähere
Ebene gewinnt. In Abläufen mit Leitlinien (mindestens ein Turn mit dem
Baustein `guidelines`) brechen unbekannte Quellen oder Abschnitts-IDs
Start und Fortsetzen mit Exit 2 ab; die Meldung nennt Bead-ID und
Feldpfad. Die Metadaten eines Vorgangs sehen dann etwa so aus:

```json
{"handoff": {"guidelines": {
  ".ki-dev/leitlinien/programmierleitlinie.de.yaml":
    {"add": ["ressourcen"], "remove": ["tests-sicherheit"]}}}}
```

Eine Quelle kann auch ki-dev ausliefern, in derselben Form `ki_dev:NAME`
wie bei `pattern_catalog`: `{ shipped = "ki_dev:ablaufentwurf" }` gibt
Repos, die Abläufe oder Ablaufpakete bauen, die Anforderungen an den
Ablaufentwurf; Turns eigener Paketabläufe erhalten daraus nichts.

**Belege:**
[Der Ablauf bestimmt den Aufbau der Übergabe](tests/test_handoff_context.py#L70) ·
[Auswahl der Leitlinien je Schritt](tests/test_guideline_roles.py#L47) ·
[Auswahl im Bead und in Eltern-Beads](tests/test_guideline_levels.py#L99) ·
[Eltern-Abschnitte über drei Ebenen](tests/test_parent_sections.py#L41)

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

### Verbrauch ohne Verhältnis zum Ergebnis

> „Der Token-Verbrauch ist der Herzschlag des Agenten.“ (19.09.)

Ohne Grenze arbeitet ein Agent weiter, auch wenn der Verbrauch in
keinem Verhältnis zum Ergebnis steht. ki-dev misst deshalb vor jedem
Aufruf. Ist eine Grenze aus dem Profil erreicht oder fehlt ein
verlangter Messwert, hält der Lauf; `resume` setzt dort fort.

- **Je Lauf:** Schritte, Agentenaufrufe, neue Tokens, Kosten,
  Restkontingent des Kontos.
- **Je Sitzung:** Kontextgröße.

Ohne Angabe von `max_agent_calls` gilt der Standard
6 je Phase des Ablaufs; ein Profilwert gilt für den ganzen Lauf.

Bei knappem Restkontingent kann der Lauf warten, statt zu halten.
`quota_wait_max_s` begrenzt die Summe der Wartezeiten eines Laufs in
Sekunden; der Standard 0 schaltet das Warten ab. Ist allein die
Kontingentreserve unterschritten, die Zurücksetzungszeit bekannt und
die Wartezeit innerhalb dieser Grenze, wartet der Lauf
(`quota_waiting`) bis zur Zurücksetzung plus 60 s, misst neu und ruft
dann auf. Fehlt danach ein frischer Messwert, entscheidet
`unmeasured_quota`: `run` ruft mit Vermerk auf, `halt` hält. Ein
Limitfehler des Aufrufs selbst hält den Lauf weiterhin an.
Die eingeplante Wartezeit zählt schon beim Beginn des Wartens voll zu
dieser Summe, auch wenn der Lauf währenddessen abbricht und mit
`resume` fortgesetzt wird.

Aufnahme [rounding-3](docs/beispiele/README.md#rounding) mit der Grenze
von einem Aufruf: Der Lauf hält vor dem Prüfer.

<!-- zitat: docs/beispiele/rounding/laeufe/rounding-3/profile.toml, Zeilen 27-28 -->
```toml
[limits]
max_agent_calls = 1             # Verbrauchsgrenze des ganzen Laufs: ein Aufruf
```
<!-- /zitat -->

<!-- zitat: docs/beispiele/rounding/laeufe/rounding-3/history.txt, Zeilen 1-4 -->
```text
Lauf rounding-3: stopped nach 1 Runde
  Runde 1  Umsetzer  done
  Runde 1  Tests     test_rounding bestanden
  Halt               Aufrufgrenze erreicht: 1
```
<!-- /zitat -->

**Belege:**
[Ein Grenzwert hält den Lauf](tests/test_runner_limits.py#L305) ·
[Ein fehlender Messwert hält den Lauf](tests/test_runner_dispatch_budget.py#L259) ·
[Fortsetzung am Halt](tests/test_runner_limits.py#L351)

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

## Ablauf-Fabrik

Ein Ablauf ist ein Paket: eine TOML-Datei mit Rollen, Zuständen und
Übergängen, bei Bedarf mit eigenen Python-Operationen. Gewählt wird es
beim Start wie bei `make -f`: `ki-dev -f NAME start AUFTRAG`. Ein
Übergang aus dem kleinsten Paket, [`kurz`](workflows/kurz/) mit
47 Zeilen TOML und 16 Zeilen Python:

<!-- zitat: workflows/kurz/kurz.toml, Zeilen 39-42 -->
```toml
[[transition]]
source = "count"
event = "counted"
target = "read"
```
<!-- /zitat -->

Welche Rollen es gibt, legt das Paket fest: neben dem Programmieren
etwa Untersuchen oder Texte prüfen.

| Ablauf | Arbeit | Im Einsatz |
|---|---|---|
| [`implement`](src/ki_dev/flow/implement.toml) | Änderung umsetzen, testen, prüfen, übernehmen | 224 Läufe an ki-dev selbst |
| [`investigate`](src/ki_dev/flow/investigate.toml) | Frage untersuchen und den Befund prüfen lassen, nur lesend | fand die verlorenen Prüfungen im [Fall unten](#im-betrieb) |
| [`materialize`](src/ki_dev/flow/materialize.toml) | groben Auftrag ausführungsreif machen und bei Bedarf in Kinder schneiden | 25 Läufe an ki-dev selbst |
| [`blindtest`](workflows/blindtest/) | Leser ohne Werkzeuge beantwortet Fragen allein aus einem Text | Verständnistest dieses README: 14 Fragen an ein lokales Modell |

- **Eigenes Paket:** ein Ordner im Suchpfad `KI_DEV_FLOW_PATH`,
  außerhalb von ki-dev; ki-dev selbst bleibt unverändert.
- **Weitere Pakete:** [`workflows/`](workflows/), darunter `reihe` für
  einen Auftrag über viele Eingaben.

**Belege:**
[Externes Paket läuft ohne Änderung an ki-dev](tests/test_flow_package_external.py#L101) ·
[Der Leser erhält nur Text und Frage](tests/test_workflow_blindtest.py#L139)

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

## Im Betrieb

ki-dev ist das Hauptwerkzeug seiner eigenen Entwicklung. Die Läufe
startet ein KI-Agent als Verwalter: Er legt Aufträge an, startet Läufe
und beantwortet Halte, über dieselben Befehle wie ein Mensch.

<pre>
 Mensch      setzt Ziele und Regeln, nimmt ab, lädt hoch
    │
 Verwalter   KI-Agent: legt Aufträge an, startet Läufe, beantwortet Halte
    │
 ki-dev      ein Lauf je Auftrag: Ablauf, Tore, Grenzen, Übergaben
    │
 Agenten     je Rolle eine eigene Sitzung; sie schreiben den Code
</pre>

- **314 Läufe** an ki-dev selbst seit dem 02.11., davon 224
  `implement`, 25 `materialize` und 20 `investigate` (Stand 26.11.).
- **240 Commits** tragen den Vermerk `Generated-by: ki-dev` mit der
  Kennung ihres Laufs (Stand 27.11.). Nachzählen:
  `git log --oneline --grep='^Generated-by: ki-dev' | wc -l`.
- **Zweites Repository:** Seit dem 26.11. führt ein weiterer Verwalter
  ki-dev an einem PHP-Projekt,
  [shared-hosting-site-toolkit](https://github.com/blaumohn/shared-hosting-site-toolkit);
  die ersten 7 Commits aus Läufen entstanden dort am selben Tag.

**Ein Fall aus dem Betrieb:**

1. **Fehler:** Ein starkes Modell (Claude Fable 5.2) löschte allein in
   einer Sitzung den alten Ausführer
   ([6fb726d](https://github.com/blaumohn/ki-dev/commit/6fb726d90a6ca67d81d97239d6ef8474da42760c)).
   Dabei gingen vier Verhaltensprüfungen verloren, die bleiben sollten.
2. **Fund:** Ein Lauf von `investigate` fand die vier Lücken.
3. **Behebung:** Ein Lauf von `implement` zog die Prüfungen nach
   ([d048a916](https://github.com/blaumohn/ki-dev/commit/d048a916e0f2dd7fac89a4d5eb59062e6924e82d)).

Die Lehre: Eine einzelne Sitzung reicht ohne unabhängige Prüfung nicht,
auch nicht mit einem starken Modell. Deshalb gehört der
[zweite Agent](#der-agent-liefert-am-auftrag-vorbei) in den Ablauf.

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

## Beispiele

Die [Beispielseite](docs/beispiele/README.md) führt drei Wege:

| Beispiel | Zeigt | Aufwand |
|---|---|---|
| [Sechs Aufnahmen](docs/beispiele/README.md#aufgenommene-läufe) | Läufe mit echten Agenten: Verlauf, Übergaben, Profil, Ereignisprotokoll | nur lesen |
| [Vorführung](docs/beispiele/README.md#vorführung-ohne-konten) | Eine Abkürzung besteht Tests und Prüfer; das Nachrechnen hält sie vor `main` auf | `make beispiel`, ohne Konten |
| [Durchgang](docs/beispiele/README.md#durchgang-mit-echten-agenten) | Widerspruch im Auftrag: Halt, Entscheidung, Übernahme, in sieben Schritten | Konto für Claude Code, Docker |

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

## Ausprobieren

Zwei Befehlsblöcke, ohne Konten und ohne Tokens. Jede Statuszeile
stammt aus `make readme-check`: Der Block lief so in einem leeren
Container; die Ausgabe darunter ist die dieses Laufs.

### 1. Einrichten

<!-- readme-script: readme-scripts/1-setup.sh -->
Beginne in einem leeren Verzeichnis. Für `make setup` brauchst du
Netz, Git ≥ 2.32, Python ≥ 3.12 mit `venv` und `pip`, Bash und Make
sowie Go und einen C-Compiler für den Bau von Beads; `make test`
braucht zusätzlich `ps` (Paket `procps`). Beads ist die
Aufgabenverwaltung, aus der ki-dev seine Aufträge liest; `bd` ist ihr
Kommandozeilenbefehl.

```bash
git clone https://github.com/blaumohn/ki-dev.git ki-dev
cd ki-dev
make setup
export PATH="$PWD/.venv/bin:$PATH"
```

<p align="right"><sub>✓ Im leeren Container ausgeführt · <a href="tests/readme/test_1_setup.sh">Test</a></sub></p>

```text
Usage: ki-dev [OPTIONS] COMMAND [ARGS]...
bd version 1.3.0
```
<!-- /readme-script -->

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

### 2. Demo ausführen

<!-- readme-script: readme-scripts/8-demo.sh -->
Bleib im Klon. Die Demo startet den Ablauf `implement` mit
vorgegebenen Antworten statt echter Agenten. Das Review fordert eine
Korrektur an und akzeptiert die zweite Runde. ki-dev führt die Tests
aus und übernimmt das Ergebnis nach `main`.

```bash
make demo
```

<p align="right"><sub>✓ Im leeren Container ausgeführt · <a href="tests/readme/test_8_demo.sh">Test</a></sub></p>

```text
Demo-Lauf mit vorgegebenen Antworten:
Runde 1  Umsetzung  abgegeben
Runde 1  Tests      bestanden
Runde 1  Prüfung    Korrektur verlangt
Runde 2  Umsetzung  Korrektur abgegeben
Runde 2  Tests      bestanden
Runde 2  Prüfung    angenommen
Übernahme  ziel/MOCK.md auf main
```

Die Ausgabe endet mit `Laufverzeichnis: <Demo-Verzeichnis>/runs/demo`.
Zwei Ebenen darüber liegt die Ergebnisdatei
`<Demo-Verzeichnis>/ziel/MOCK.md` auf `main`. Mit echten Agenten geht
es im [Durchgang](docs/beispiele/README.md#durchgang-mit-echten-agenten)
weiter.
<!-- /readme-script -->

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

## Ausblick

Geplant, noch nicht gebaut:

- **Abflachung:** Lange Planungssitzungen werden zu einem Stand ohne
  Historie verdichtet.
- **Verbrauch als Signal:** Messwerte helfen, Aufgaben zu schneiden und
  Budgets zu schätzen.
- **Verwalter mit mehr Spielraum:** Er wählt Ablauf und Profil je
  Aufgabe selbst.

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

## Projekt

| Ort | Inhalt |
|---|---|
| [`src/ki_dev/`](src/ki_dev/) | Gerüst: Ausführer (`runner/`), Übergaben (`handoff/`), Anbindung der Agenten (`adapter/`) |
| [`src/ki_dev/flow/`](src/ki_dev/flow/) · [`workflows/`](workflows/) | Ablaufpakete und ihre Muster |
| [`examples/`](examples/) · [`docs/beispiele/`](docs/beispiele/README.md) | Eingaben der Beispiele · Anleitung und Aufnahmen |
| [`tests/`](tests/README.md) | rund 4000 Testfälle, Übersicht nach Bereich |

Wie Gerüst, Ablaufpaket und Profil im Code zusammenwirken und wo
Prozess, Mount, Laufdaten und Commit entstehen, zeigt der
[Systementwurf](docs/systementwurf.de.md).

<!-- readme-script: readme-scripts/7-entwickeln.sh -->
Prüfungen im Klon; `readme-check` braucht Docker, `spec-test`
darf rot enden:

```bash
make test
make spec-test
make readme-check
```

<p align="right"><sub>○ Ungeprüft: make readme-check ist dieser Lauf · <a href="tests/readme/test_7_entwickeln.sh">Test</a></sub></p>
<!-- /readme-script -->

[Arbeitsregeln](docs/arbeitsregeln.de.md) · [MIT-Lizenz](LICENSE) ·
Fragen und Zusammenarbeit: ein Issue öffnen oder
[@blaumohn](https://github.com/blaumohn) ansprechen.
