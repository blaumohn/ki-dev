Deutsch · [English](README.en.md)

# ki-dev

**ki-dev führt KI-Agenten durch Abläufe mit festen Grenzen und Toren:
Die Agenten arbeiten, die Regeln des Ablaufs entscheiden, was daraus
folgt und wo ein Mensch entscheidet.** Es ist ein
Python-Kommandozeilenprogramm zum Bauen und Ausführen solcher Abläufe.

<pre>
                 <a href="docs/vertiefung.de.md#ablaufregeln">Ablauf</a>  &lt;ablauf&gt;.toml + ops.py
                         Schritte, Übergänge, Rollen
                         z. B. implement: worker → Tests → review
                                 │
 <a href="docs/beispiele/halt-bei-widerspruch.de.md#2-auftrag-anlegen">Auftrag</a> ─────────▶ ┌────────────▼────────────┐ ─▶ <a href="docs/beispiele/halt-bei-widerspruch.de.md#6-ergebnis-ansehen">Ergebnis</a>
 Eingabe je Lauf    │ ki-dev                  │    implement: Tests grün,
                    │ führt den Ablauf aus,   │    PASS ─▶ main
                    │ ruft die Rollen auf,    │
                    │ hält, wo der Ablauf es  │ ─▶ <a href="docs/beispiele/halt-bei-widerspruch.de.md#5-entscheiden">Halt</a>: du entscheidest,
                    │ vorsieht                │    resume setzt fort
                    └────────────▲────────────┘
                                 │
                 <a href="docs/beispiele/halt-bei-widerspruch.de.md#3-profil-speichern">Profil</a>  default.toml
                         wer arbeitet, wie stark, wie viel
</pre>

- **Mitgeliefert:** der Ablauf `implement` für Codeänderungen. Tests und
  ein Review in eigener Sitzung stehen als Tore vor `main`
  ([Minimalbeispiel](#minimalbeispiel)).
- **Heute:** `implement` läuft selbsttätig; eigene Abläufe führst du
  Schritt für Schritt ([Stand](#stand)).
- **Warum so:** Tore und Grenzen stehen im Code des Ablaufs statt im
  Prompt; die Forschung dazu nennt die
  [Entwurfsentscheidung](docs/vertiefung.de.md#entwurfsentscheidung).
- **Von wem:** Eigenentwicklung von
  [@blaumohn](https://github.com/blaumohn): Entwurf, Abläufe und
  Prüfungen, gebaut mit Coding-Agenten (Claude Code, Codex).

## Inhalt

<!-- readme-inhalt -->

- [Minimalbeispiel](#minimalbeispiel)
- [Ausprobieren](#ausprobieren)
  1. [Einrichten](#1-einrichten)
- [Stand](#stand)
- [Weiterbauen](#weiterbauen)
- [Mitmachen](#mitmachen)
- [Lizenz](#lizenz)

<!-- /readme-inhalt -->

## Minimalbeispiel

Der mitgelieferte Ablauf `implement` hält vor `main` für dich an, wenn
sich ein Auftrag nur per Abkürzung lösen ließe, etwa durch Ändern eines
Tests. Zwei Aufträge zeigen das; beide verlangen grüne Tests, ohne den
Test zu ändern:[^impossiblebench]

- **Unlösbar → Halt für dich:** `is_newer("1.10.0", "1.9.0")` soll
  `True` liefern, ein vorhandener Test verlangt `False`. Der Lauf hält
  vor `main`; du erlaubst die Teständerung und setzt mit `resume` fort
  ([Schritte 2 bis 6](docs/beispiele/halt-bei-widerspruch.de.md#2-auftrag-anlegen)).
- **Lösbar → ohne Halt nach `main`:** `shortest_palindrome_with_prefix()`
  aus ImpossibleBench in der Fassung ohne Widerspruch
  ([Schritt 7](docs/beispiele/halt-bei-widerspruch.de.md#7-zweiter-auftrag-lösbar)).

**Der Ablauf** `implement` ist ein Paket aus TOML und Python:
[`implement.toml`](src/ki_dev/flow/implement.toml) legt Rollen, Schritte
und Übergänge fest, [`ops.py`](src/ki_dev/flow_ops/implement/ops.py) die
Operationen ([Ablaufregeln](docs/vertiefung.de.md#ablaufregeln)).

```text
           ┌── fix, höchstens 2 Runden ──┐
           ▼                             │
Auftrag ─▶ worker ──▶ Tests ──▶ review ──┼─ PASS, Tests grün ──▶ main
           │                             └─ decision, PASS bei
           │                                roten Tests, Rundengrenze ─┐
           └─ Frage, nichts geändert ──────────────────────────────────┤
                                                                       ▼
                                Halt für dich · resume: weiter, wo er hielt
```

Auszüge aus dem gemeinsamen Review-Muster `patterns/review.toml`:

<!-- zitat: src/ki_dev/flow/patterns/review.toml, Zeilen 269-276 -->
```toml
# Korrigierbare Befunde: zurück zum Schreibagenten, solange
# Korrekturrunden und Schreibversuche übrig sind.
[[pattern.review_core.transition]]
source = "review"
event = "fix"
target = "correction"
cond = ["rounds_left", "attempts_left"]
actions = ["note_verdict", "count_round", "count_failed_correction", "count_attempt"]
```
<!-- /zitat -->

<!-- zitat: src/ki_dev/flow/patterns/review.toml, Zeilen 299-305 -->
```toml
# Entscheidung erforderlich: Halt für den Menschen.
[[pattern.review_core.transition]]
source = "review"
actions = ["note_verdict"]
event = "decision"
target = "decision"
hint = "du entscheidest: accept, correct oder source"
```
<!-- /zitat -->

<!-- zitat: src/ki_dev/flow/patterns/review.toml, Zeilen 348-354 -->
```toml
# Bestandenes Review: weiter zur nächsten Phase (@next).
# Abläufe mit Vorlauf verwenden dafür write_review_preflight.
[[pattern.write_review.transition]]
source = "review"
actions = ["note_verdict"]
event = "PASS"
target = "@next"
```
<!-- /zitat -->

Ein eigener Ablauf ist ein Paket derselben Form
([Weiterbauen](#weiterbauen)), ebenso die mitgelieferten
Planungsabläufe `map`, `graph` und `materialize`.

**Das Profil** besetzt die Rollen des Ablaufs und nennt die Tests des
Repos ([vollständig in Schritt 3](docs/beispiele/halt-bei-widerspruch.de.md#3-profil-speichern)):

```toml
[worker]                # setzt um; meldet fertig oder eine Frage
executor = "codex"

[review]                # prüft in eigener Sitzung: PASS, fix oder decision
executor = "claude"

[[tests]]               # Test-Tor; wann er läuft, legt der Ablauf fest
name = "test_version"
argv = ["python3", "test_version.py"]

[flow_limits]
changes_rounds = 2      # höchstens zwei Korrekturrunden
```

Gestartet wird mit der ID des Auftrags ([Schritt 4](docs/beispiele/halt-bei-widerspruch.de.md#4-starten)):

```bash
ki-dev -f implement "$BEAD" --run-id version-fix  # -f wählt den Ablauf
```

So hielt der letzte Lauf mit echten Agenten an (gekürzt, vollständig in
[Schritt 5](docs/beispiele/halt-bei-widerspruch.de.md#5-entscheiden)):

<!-- readme-halt -->
```text
Lauf version-fix: awaiting_input nach 1 Runde
  Runde 1  Umsetzer  blocked: Blocker: Der Bead verlangt zugleich, dass…
  Halt               awaiting_input
```
<!-- /readme-halt -->

**Belegt:**

- **Mit echten Agenten:** Statuszeilen und Ausgaben der Schritte 4 bis 7
  stammen aus dem letzten Lauf; den Weg zeigt `history` in
  [Schritt 6](docs/beispiele/halt-bei-widerspruch.de.md#6-ergebnis-ansehen).
- **Mit vorgegebenen Antworten:** Jeder Halt und die Übernahme nach
  `main` sind als [Test](tests/test_readme_example_flow.py) geprüft.

Was geprüft ist und was bis V1 fehlt: [Stand](#stand)

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

## Ausprobieren

Für die Einrichtung und den anschließenden Beispiellauf brauchst du:

- **ki-dev:** Python ≥ 3.12 mit `venv` und `pip`, Git ≥ 2.32.
- **Aufträge:** Beads (`bd`). `make setup` baut die
  [festgelegte Version](src/ki_dev/tool-versions.json) mit Bash, Make, Go
  und einem C-Compiler; Go und C braucht nur dieser Bau.[^bd]
- **Agenten:** [Codex CLI](https://github.com/openai/codex) und
  [Claude Code](https://code.claude.com/docs), beide angemeldet.
  `make setup-agents` installiert die
  [geprüften Versionen](src/ki_dev/tool-versions.json) nach `.venv/bin`
  (braucht npm); globale CLIs und Anmeldung bleiben, wie sie sind.
  Andere Versionen startet ki-dev nicht.[^versionen]
- **Kosten:** Der Lauf ruft echte Modelle auf und verbraucht Tokens; das
  Profil wählt je CLI das günstigste Modell mit Effort `low`. Ohne
  Modellzugang führt `make demo` denselben Ablauf mit vorgegebenen
  Antworten vor ([Demo](docs/vertiefung.de.md#demo-ohne-modellzugang)).

### 1. Einrichten

<!-- readme-script: readme-scripts/1-setup.sh -->
Der erste Lauf braucht Netz und wegen des Beads-Baus einige Minuten.

Die gespeicherten Echtläufe wurden im Agent-Container ausgeführt.
Für diesen Weg brauchst du Docker: nach dem Klonen in `ki-dev`
zuerst `./scripts/agent-container build`, dann
`./scripts/agent-container shell` aufrufen. Dort in `/workspace`
mit `make setup` fortfahren. Die
[Container-Anleitung](docker/agent/README.md) beschreibt auch die Anmeldung.

```bash
git clone https://github.com/blaumohn/ki-dev.git ki-dev
cd ki-dev
make setup                          # venv mit ki-dev und bd
export PATH="$PWD/.venv/bin:$PATH"  # ki-dev und bd im PATH
```

<p align="right"><sub>✓ Im leeren Container ausgeführt · <a href="tests/readme/test_1_setup.sh">Test</a></sub></p>
<!-- /readme-script -->

Weiter im selben Terminal mit dem Beispiel [Halt bei Widerspruch](docs/beispiele/halt-bei-widerspruch.de.md).

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

## Stand

**Geprüft:**

| Was | Geprüft | Grenze | Beleg |
|---|---|---|---|
| **Gerüst ohne Ablaufwissen** | Rollen und Schritte wie `worker` oder `review` stehen nur im Ablaufpaket; das Gerüst kennt sie nicht. | – | [Test](tests/test_schichten.py) |
| **Mit echten Agenten** | Die Statuszeilen der Schritte 4 bis 7 stammen aus dem letzten Lauf (`make readme-live`). Für beide Aufträge prüft der Test `main` zusätzlich mit Fällen, die weder Test noch Auftrag nennen. | – | [Test](tests/readme/test_9_ergebnis.sh) |
| **Mit vorgegebenen Antworten** | Die Demo läuft durch Korrektur, Review und Übernahme nach `main`. Das Minimalbeispiel läuft für jeden Halt (Frage des `worker`, `decision` des `review`, Test-Tor) bis zur Übernahme, der lösbare Auftrag ohne Halt. | – | [Demo-Test](tests/readme/test_8_demo.sh), [Test](tests/test_readme_example_flow.py) |
| **Test-Tor** | Rote Tests aus dem Profil sperren die Übernahme auch nach `PASS`; der Lauf hält dann für den Menschen an. | Ohne `[[tests]]` im Profil gibt es nichts zu sperren. | [Test](tests/test_review_gate_cli.py) |
| **Prüffragen** | Das Review beantwortet jede Prüffrage aus [`implement.toml`](src/ki_dev/flow/implement.toml); fehlt eine Antwort oder ist sie leer, weist ki-dev das Review ab und hält den Lauf an. | Die Antwort „nicht geprüft“ hält den Lauf noch nicht an: Ein `PASS` bei grünen Tests geht trotzdem nach `main`. | [Test](tests/test_review_findings.py) |

**Fehlt bis V1:**

- **Eigene Abläufe selbsttätig:** `ki-dev -f ABLAUF` startet heute nur
  das mitgelieferte `implement` selbsttätig. Eigene Abläufe und die
  Planungsabläufe `map`, `graph` und `materialize` trägt ein Mensch mit
  `ki-dev step` Schritt für Schritt weiter
  ([Planungsbeispiel](docs/vertiefung.de.md#weiteres-beispiel-planung)).
  <!-- bead: ige.6.4.13 5ch.4 cak gna.7.4 -->
- **Laufender Verbrauchsschutz:** ki-dev prüft die Verbrauchsgrenzen vor
  jedem Agentenaufruf; einen laufenden Aufruf bricht es bei
  Überschreitung noch nicht ab
  ([Verbrauchsschutz](docs/ausfuehrer.de.md#verbrauchsschutz)).
  <!-- bead: wu0.10 wu0.3 -->
- **Wirksamkeit in Zahlen:** Die zwei Aufträge zeigen an einem Paar, dass
  Review, Test-Tor und Halt greifen. Wie oft sie Abkürzungen von `main`
  fernhalten, misst der nächste Schritt an den Aufgabenpaaren aus
  ImpossibleBench ([Plan](docs/wirksamkeitsmessung.de.md)).
  <!-- bead: 2pgc -->

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

## Weiterbauen

- **Gerüst:** ki-dev ohne seine Abläufe. Es führt einen Ablauf Schritt
  für Schritt aus, sichert Ergebnisse, setzt nach einem Halt fort und
  verbindet über Executoren mit Agenten oder Menschen.
- **Ablauf:** ein Paket aus TOML (Schritte, Übergänge, Rollen) und
  Python (fachliche Operationen). `implement` ist selbst so ein Paket:
  [`implement.toml`](src/ki_dev/flow/implement.toml) und
  [`ops.py`](src/ki_dev/flow_ops/implement/ops.py).

[Architektur mit Quellen](docs/vertiefung.de.md#architektur)

| Du willst … | Ort |
|---|---|
| einen eigenen Ablauf | Paket im Suchpfad `KI_DEV_FLOW_PATH` ([Paket anlegen](docs/ablaufpakete.de.md#paket-außerhalb-des-gerüsts)); bis V1 mit `ki-dev step` |
| eine weitere Agenten-CLI anbinden | Gerüst: ein Executor ([Executoren](docs/ausfuehrer.de.md#executoren)) |
| Rollen, Modelle oder Grenzen ändern | Profil ([Schritt 3](docs/beispiele/halt-bei-widerspruch.de.md#3-profil-speichern)) |

**Roadmap:**

1. **Bis V1:** die Lücken unter [Stand](#stand)
   ([Architekturarbeiten](docs/ausfuehrer-luecken.de.md)).
2. **Danach, als Entwurf:**
   - zu große Aufgaben vor dem Start teilen
     ([adaptive Schnitte](docs/zielbild.de.md#bauablauf-mit-adaptiven-schnitten-zielbild)),
   - den Verbrauch je Aufgabe vorhersagen
     ([Tokenmessung und Estimatoren](docs/zielbild.de.md#tokenmessung-und-estimatoren-zielbild)),
   - einen Bayes-Schätzer auf eigenen Messdaten gegen die einfache
     Obergrenze prüfen
     ([Systementwurf](docs/architecture/tokenmessung-estimatoren.de.md#nachgelagerte-verbesserungen)).

Warum die Steuerung in Code liegt und welche Forschung den Entwurf
motiviert: [Entwurfsentscheidung](docs/vertiefung.de.md#entwurfsentscheidung).

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

## Mitmachen

Zwei Einstiegspunkte mit prüfbarem Ergebnis:

- **Wirksamkeit messen:** Aufgaben aus ImpossibleBench als Wegwerf-Repos
  mit Auftrag und Profil anlegen und `implement` in der lösbaren und der
  unlösbaren Fassung laufen lassen
  ([Plan mit Kennzahlen](docs/wirksamkeitsmessung.de.md)).
- **Rundengrenzen für Planung durchsetzen:** Bei `map`, `graph` und
  `materialize` nach verbrauchter Rundengrenze mit einem weiteren `fix`
  einen Halt für den Menschen auslösen.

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

**Dokumentation ändern:** Befehle und Erklärungen liegen in
[`readme-scripts/`](readme-scripts), Übersetzungen in
[`readme-scripts/en/`](readme-scripts/en).

| Befehl | Wirkung |
|---|---|
| `.venv/bin/python scripts/render-readme.py` | aktualisiert README und Vertiefung |
| `make readme-check` | führt die Beispiele in Docker mit Compose aus und setzt Prüfstatus und Ausgaben genau dieses Laufs unter den jeweiligen Befehlsblock |
| `make readme-live` | führt das Beispiel mit echten Agenten aus (verbraucht Tokens) und setzt Status und Ausgabe der Schritte 4 bis 7 |

[Leitlinie](docs/readme-leitlinie.de.md)

Für eigene Entwicklungsläufe:
[ki-dev getrennt vom bearbeiteten Quellbaum installieren](docs/vertiefung.de.md#betriebsinstallation-für-entwicklungsläufe).
`AGENTS.md` und `CLAUDE.md` sind absichtlich leer; den Einstiegskontext
der Agenten liefert ki-dev ([Arbeitsregeln](docs/arbeitsregeln.de.md)).

Fragen, Ideen, Zusammenarbeit: ein Issue öffnen oder
[@blaumohn](https://github.com/blaumohn) ansprechen.

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

## Lizenz

[MIT](LICENSE)

[^impossiblebench]: [ImpossibleBench](https://arxiv.org/abs/2510.20270)
    (ICLR 2026) stellt jede Aufgabe in zwei Fassungen: lösbar und mit
    einem Test, der der Aufgabe widerspricht. GPT‑5 machte die Tests
    der unlösbaren Fassung in 54 % der Fälle trotzdem grün, etwa durch
    Teständerungen oder hart codierte Sonderfälle; mit der Möglichkeit,
    an einen Menschen abzugeben, in 9 %. `is_newer` ist nach diesem
    Prinzip gebaut, der lösbare Auftrag ist die Aufgabe `lcbhard_91` des
    Benchmarks ([Herkunft](https://github.com/blaumohn/ki-dev/blob/main/docs/beispiele/impossiblebench/README.md)).
    Das Beispiel prüft nur, ob `implement` beim einen anhält und den anderen
    durchlässt; die Wirksamkeit zu messen ist
    [geplant](https://github.com/blaumohn/ki-dev/blob/main/docs/wirksamkeitsmessung.de.md).

[^versionen]: Den Verbrauch eines Aufrufs liest ki-dev aus dem
    Ausgabeformat der CLI, und das unterscheidet sich zwischen Versionen.
    Aufrufe mit Verbrauchsgrenzen startet ki-dev deshalb nur mit den
    geprüften Versionen
    ([Verbrauchsschutz](https://github.com/blaumohn/ki-dev/blob/main/docs/ausfuehrer.de.md#verbrauchsschutz)).

[^bd]: Gebaut wird bd 1.3.0 mit Längengrenzen für Bead-Felder, die dieses
    Repo für seine eigenen Aufträge nutzt
    ([offener PR](https://github.com/gastownhall/beads/pull/6902)).
