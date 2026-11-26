[English](README.en.md)

# ki-dev

ki-dev steuert wiederholbare Arbeitsabläufe für KI-Agenten in Git-Repositories.

```text
Auftrag → [Bearbeitung → Tests und Review] ─┬→ Ergebnis
                                            ├→ Korrektur → neue Runde
                                            └→ Halt → Mensch entscheidet
```

Das **Gerüst** führt Abläufe aus und stellt gemeinsame Bausteine wie
Übergaben an Agenten und Laufprotokolle bereit. Ein **Ablaufpaket** beschreibt
Rollen wie Umsetzer und Prüfer, Schritte und Übergänge in TOML und kann
eigene Python-Operationen mitbringen. Das beim Start gewählte **Profil**
besetzt die Rollen, legt die Tests fest und begrenzt die Zahl der
Agentenaufrufe, wo ki-dev sie zählen kann. Paket und Profil liegen
außerhalb des Gerüsts. Mitgelieferte Pakete nutzen dasselbe Gerüst:
`implement` setzt eine Änderung um und prüft sie, `investigate`
untersucht eine Frage und lässt den Befund prüfen, `materialize` macht
einen groben Auftrag ausführungsreif.

## ki-dev entwickelt ki-dev weiter

Eine Untersuchung (`investigate`) fand vier Verhaltensprüfungen, die nach
zwei Änderungen fehlten; Mitautor beider war das KI-Modell Fable 5.2.
Eine Umsetzung (`implement`) stellte sie wieder her.
[6fb726d: frühere Ablaufsteuerung entfernt](https://github.com/blaumohn/ki-dev/commit/6fb726d90a6ca67d81d97239d6ef8474da42760c) ·
[d05fe10: u. a. Doku-Wortlauttests entfernt](https://github.com/blaumohn/ki-dev/commit/d05fe108dd2a237f5b35d694d821ec13703b8dd2) ·
[d048a916: Prüfungen wiederhergestellt](https://github.com/blaumohn/ki-dev/commit/d048a916e0f2dd7fac89a4d5eb59062e6924e82d)

## Wo die Abläufe liegen

[Mitgelieferte Pakete](src/ki_dev/flow/) · [weitere Abläufe](workflows/)

Die Auswertung vom 25.11.2026 erfasste 265 Läufe an ki-dev und 20 an
anderen Repositories. Darunter zeigten Vorführungen `implement_recheck`
(Umsetzung mit Nachprüfung) und `schichten` (Umsetzung mit Prüfung je
Regel) im Einsatz. Sechs weitere Abläufe sind nur durch vorgegebene
Antworten oder Testaufbauten belegt.

## Was sich nachprüfen lässt

- ki-dev startet externe Pakete. [Test K-01](tests/test_flow_package_external.py#L101)
- Pakete können eigene Operationen ausführen. [Test K-02](tests/test_flow_package_own_ops.py#L228)
- Der Ablauf legt die Reihenfolge der Abschnitte einer Übergabe fest. [Test K-03](tests/test_handoff_context.py#L70)
- Fehlgeschlagene Tests sperren die Übernahme. [Test K-04](tests/test_review_gate_cli.py#L208)
- Eine Antwort setzt einen Lauf am Halt fort. [Test K-05](tests/test_runner_cli_resume.py#L259)
- ki-dev begrenzt Agentenaufrufe, wo es sie zählen kann. [Test K-06](tests/test_runner_dispatch_budget.py#L274)
- `workdir init` legt ein Repository mit offener Aufgabe und Kopien der Eingabedateien an. [Test K-07](tests/test_workdir_init.py#L98)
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
sowie Go und einen C-Compiler für den Bau von Beads. Beads ist die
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
`<Demo-Verzeichnis>/ziel/MOCK.md` auf `main`.
Für Läufe mit echten Agenten brauchst du Zugang zu einem Modell und
eine installierte, angemeldete Agenten-CLI, also das
Kommandozeilenprogramm eines Agenten wie Codex oder Claude Code;
`make setup-agents` installiert Codex und Claude Code.
<!-- /readme-script -->

## Projekt

[Arbeitsregeln](docs/arbeitsregeln.de.md) · [MIT-Lizenz](LICENSE)
