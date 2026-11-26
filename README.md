[English](README.en.md)

# ki-dev

ki-dev steuert wiederholbare Arbeitsabläufe für KI-Agenten in Git-Repositories.

```text
Auftrag → [Bearbeitung → Tests und Review] ─┬→ Ergebnis
                                            ├→ Korrektur → neue Runde
                                            └→ Halt → Mensch entscheidet
```

Das **Gerüst** führt Abläufe aus und stellt gemeinsame Operationen und
Adapter bereit, über die Menschen und Agenten Aufgaben erhalten und
antworten. Ein **Ablaufpaket** beschreibt Rollen, Schritte und Übergänge
in TOML und kann eigene Python-Operationen mitbringen. Das beim Start
gewählte **Profil** besetzt die Rollen und legt Tests und Aufrufgrenzen
fest. Paket und Profil sind vom Gerüst getrennt.

## ki-dev entwickelt ki-dev weiter

`investigate` fand in `gegenpruefung-1` vier verlorene Verhaltensprüfungen
nach zwei Commits mit Fable 5.2 als Mitautor. `implement` stellte sie
in `nachzug-1` wieder her.
[6fb726d](https://github.com/blaumohn/ki-dev/commit/6fb726d90a6ca67d81d97239d6ef8474da42760c) ·
[d05fe10](https://github.com/blaumohn/ki-dev/commit/d05fe108dd2a237f5b35d694d821ec13703b8dd2) ·
[d048a916](https://github.com/blaumohn/ki-dev/commit/d048a916e0f2dd7fac89a4d5eb59062e6924e82d)

## Wo die Abläufe liegen

Hier findest du die [mitgelieferten Pakete](src/ki_dev/flow/) und
[weitere Abläufe](workflows/).

Die Auswertung vom 25.11.2026 erfasste 265 Läufe an ki-dev und 20 externe
Läufe. In diesem Bestand waren `implement_recheck` und `schichten` in
Vorführungen belegt, `map`, `graph`, `materialize`, `reihe`, `kurz`
und `umgebung` in Mock-Läufen oder Testaufbauten.

## Was sich nachprüfen lässt

- ki-dev startet externe Pakete. [Test K-01](tests/test_flow_package_external.py#L101)
- Pakete können eigene Operationen ausführen. [Test K-02](tests/test_flow_package_own_ops.py#L228)
- Der Ablauf legt die Reihenfolge der Übergabeabschnitte fest. [Test K-03](tests/test_handoff_context.py#L70)
- Fehlgeschlagene Tests sperren die Übernahme. [Test K-04](tests/test_review_gate_cli.py#L208)
- Eine Antwort setzt einen Lauf am Halt fort. [Test K-05](tests/test_runner_cli_resume.py#L259)
- ki-dev begrenzt Aufrufe bei Ausführern, die sie zählen. [Test K-06](tests/test_runner_dispatch_budget.py#L274)
- `workdir init` legt Repository, Vorgang und Eingabekopien an. [Test K-07](tests/test_workdir_init.py#L98)
- `investigate` gibt den Befund zur Prüfung weiter. [Test K-08](tests/test_investigate_flow.py#L72)

## Centbeträge runden

Widersprüchliche Tests für Halbwerte bringen den Lauf zum Halt. Der Mensch
entscheidet, dass bei Halbwerten aufgerundet wird, und korrigiert den
Auftrag. Der Lauf setzt fort, prüft die Lösung und übernimmt sie.
[Verlauf](docs/beispiele/rounding/laeufe/rounding-2/history.txt) ·
[Übergabe an den Umsetzer](docs/beispiele/rounding/laeufe/rounding-1/handoff-worker.md) ·
[Übergabe an den Prüfer](docs/beispiele/rounding/laeufe/rounding-1/handoff-review.md) ·
[Übergabe nach der Entscheidung](docs/beispiele/rounding/laeufe/rounding-2/handoff-worker-after-decision.md)

## Ausprobieren

### 1. Einrichten

<!-- readme-script: readme-scripts/1-setup.sh -->
Beginne in einem leeren Verzeichnis. Für `make setup` brauchst du
Netz, Git ≥ 2.32, Python ≥ 3.12 mit `venv` und `pip`, Bash und Make
sowie Go und einen C-Compiler für den Bau von Beads.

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

### 2. Demo ausführen

<!-- readme-script: readme-scripts/8-demo.sh -->
Bleib im Klon. Die Demo startet den Ablauf `implement` mit
vorgegebenen Antworten. Das Review fordert eine Korrektur an und
akzeptiert die zweite Runde. ki-dev führt die Tests aus und übernimmt
das Ergebnis nach `main`.

```bash
make demo
```

<p align="right"><sub>✓ Im leeren Container ausgeführt · <a href="tests/readme/test_8_demo.sh">Test</a></sub></p>

```text
Demo-Verlauf (Platzhalter-Agenten mit vorgegebenen Antworten):
Lauf demo: finished nach 2 Runden
  Runde 1  Umsetzer  done
  Runde 1  Tests     mock-datei bestanden
  Runde 1  Review    fix (AC1): vorgegebene Antwort
                     fake_only: nichts gefunden
                     invalid_input: nichts gefunden
                     open_notes: nichts gefunden
                     out_of_scope: nichts gefunden
  Runde 2  Umsetzer  done
  Runde 2  Tests     mock-datei bestanden
  Runde 2  Review    PASS…
  Runde 2  ki-dev    frozen
  Runde 2  ki-dev    history_finalized
  Runde 2  ki-dev    final_ok
  Runde 2  ki-dev    integrated
  Abschluss          Fast-forward integriert
Datei auf main: ziel/MOCK.md
  Runde demo:1
  Runde demo:3
```

Auf `main` liegt die Ergebnisdatei `ziel/MOCK.md` im Demo-Verzeichnis.
Das Demo-Verzeichnis liegt zwei Ebenen über dem ausgegebenen
Laufverzeichnis `runs/demo`.
<!-- /readme-script -->

Für Läufe mit echten Agenten brauchst du Zugang zu einem Modell.

## Projekt

[Arbeitsregeln](docs/arbeitsregeln.de.md) · [MIT-Lizenz](LICENSE)
