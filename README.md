[English](README.en.md)

# ki-dev

ki-dev baut und führt Abläufe für KI-Agenten aus: eine Ablauf-Fabrik,
kein fester Dev-Review-Loop.

Beispiel des Pakets `implement`: Agenten melden Ereignisse, das Paket
wählt die Kante.

```text
Auftrag → Umsetzer ─done→ Tests → Prüfer ─PASS→ Ergebnis
             │                        └─fix→ neue Runde
             └─blocked→ Halt → Mensch entscheidet → resume
```

## Warum

- **Am Auftrag vorbei:** „Zum Kellner: Ich habe einen Fisch bestellt, und Sie bringen mir ein Kilo Erdnüsse!“ (19.11.)
- **Unlösbares:** „Agenten hören in solchen Fällen nicht von selbst auf, sondern versuchen nur weitere Wege: hoher Token-Verbrauch.“ (19.09.)
- **Kontexte wachsen:** „Globale Prompts wie AGENTS.md heißen großer Overhead und Inkohärenz.“ (25.10.)
- **Verbrauch:** „Der Token-Verbrauch ist der Herzschlag des Agenten.“ (19.09.)

<sub>19.11. Quellen-Bead 9wr9 · 19.09. Quellen-Bead lfmz · 25.10. Quellen-Bead 1m7q · 19.09. Quellen-Bead lfmz</sub>

## Was ki-dev tut

**Ablauf-Fabrik.** Ein Paket aus Ablauf-TOML und eigenen Operationen
legt Rollen und Kanten außerhalb des Gerüsts fest; das Gerüst führt
den Ablauf als Zustandsmaschine aus. Das beim Start gewählte Profil
besetzt die Rollen und setzt Prüfbefehle. Arbeitsarten:
`implement` setzt um, `investigate` untersucht.
[K-01](tests/test_flow_package_external.py#L101)
[K-02](tests/test_flow_package_own_ops.py#L228)
[K-08](tests/test_investigate_flow.py#L72)

**Übergabe je Aufruf.** Aus Auftrag, Rolle, Ablaufschritt und
bisherigem Lauf erhält jeder Aufruf nur seinen Ausschnitt; ein globaler
Prompt wächst und verdeckt das Wichtige.
[Umsetzerübergabe](docs/beispiele/rounding/laeufe/rounding-1/handoff-worker.md)
[K-03](tests/test_handoff_context.py#L70)

**Verbrauch.** Für wenige Abo-Konten und kleines Budget begrenzt
das Profil je Lauf Schritte, Agentenaufrufe, neue Tokens,
Kosten und Restkontingent, je Sitzung die Kontextgröße. Eine erreichte
Grenze oder ein fehlender Pflichtmesswert hält den Lauf an;
`resume` setzt dort fort.
[K-06](tests/test_runner_dispatch_budget.py#L274)
[Fortsetzung](tests/test_runner_limits.py#L369)

**Halt und unabhängige Prüfung.** Im Rundungslauf meldet der Umsetzer
widersprüchliche Tests (`blocked`), statt zu raten; der Lauf hält bis
zur Entscheidung des Menschen. Erst laufen die Tests ohne Modell, dann
urteilt der Prüfer in getrennter Sitzung, nur lesend. Sonst braucht der Lauf keinen Menschen; Abnahme und
Hochladen bleiben bei ihm.
[Verlauf](docs/beispiele/rounding/laeufe/rounding-2/history.txt)
[Entscheidung](docs/beispiele/rounding/laeufe/rounding-2/handoff-worker-after-decision.md)
[Prüferübergabe](docs/beispiele/rounding/laeufe/rounding-1/handoff-review.md)
[K-04](tests/test_review_gate_cli.py#L208)
[K-05](tests/test_runner_cli_resume.py#L259)

**Eigener Betrieb.** Ein schlanker KI-Verwalter startet und betreut
Läufe mit den Befehlen eines Menschen (`start`, `resume`,
`status`, `history`;
[Stand a60a7afb](https://github.com/blaumohn/ki-dev/blob/a60a7afbf9b6e2ec046e2bb30b623c9087d3d988/README.md#ki-dev-an-sich-selbst)).
ki-dev ist so Hauptwerkzeug seiner Entwicklung: 223 Commits seit
02.11. tragen `Generated-by: ki-dev`
(Stand 342177c,
`git log --oneline --grep='^Generated-by: ki-dev' | wc -l`). Eine
einzelne Sitzung ohne ki-dev löschte Prüfungen
([6fb726d](https://github.com/blaumohn/ki-dev/commit/6fb726d90a6ca67d81d97239d6ef8474da42760c),
[d05fe10](https://github.com/blaumohn/ki-dev/commit/d05fe108dd2a237f5b35d694d821ec13703b8dd2));
ein ki-dev-Lauf zog vier Verhaltensprüfungen nach
([d048a916](https://github.com/blaumohn/ki-dev/commit/d048a916e0f2dd7fac89a4d5eb59062e6924e82d)).
Daher: Ablauf mit unabhängiger Prüfung statt einzelner Sitzung.

## Ausblick

Geplant: Der Verwalter wählt Abläufe und Profile selbst,
Planungssitzungen werden verdichtet, der Verbrauch wird zum
Betriebssignal.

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

Abläufe liegen in [src/ki_dev/flow/](src/ki_dev/flow/) und
[workflows/](workflows/). `workdir init` legt ein Repository mit offener
Aufgabe und Kopien der Eingabedateien an
([Test K-07](tests/test_workdir_init.py#L98)).

[Arbeitsregeln](docs/arbeitsregeln.de.md) · [MIT-Lizenz](LICENSE)
