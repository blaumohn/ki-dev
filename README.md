[English](README.en.md)

# ki-dev

ki-dev baut und führt Abläufe für KI-Agenten aus: eine Ablauf-Fabrik,
kein fester Dev-Review-Loop. Gebaut für Einzelne und kleine Teams
mit wenigen Abo-Konten.

Beispiel `implement`: Agenten melden Ereignisse, das Paket
bestimmt den nächsten Schritt.

```text
Auftrag → Umsetzer ─done→ Tests → Prüfer ─PASS→ Ergebnis
             │                        └─fix→ neue Runde
             └─blocked→ Halt → Mensch entscheidet → resume
```

## Probleme und Antworten

- **Am Auftrag vorbei:** „Zum Kellner: Ich habe einen Fisch bestellt, und Sie bringen mir ein Kilo Erdnüsse!“ (19.11.)

  Zuerst laufen Tests ohne Modell. Rote Tests sperren Prüfung und
  Übernahme, also das Übertragen des geprüften Ergebnisses ins
  konfigurierte Ziel (etwa `main`); ein Teillauf erreicht höchstens ein
  Zwischenreview, keine Freigabe. Dann urteilt ein zweiter Agent in
  eigener Sitzung: rein lesend, ohne Verlauf des Umsetzers, mit
  Auftrag, Diff und Prüfbericht. Im Agent-Container erzwingt ki-dev den
  Lesezugriff, sonst gibt ihn das Paket vor.
  [Tests vor dem Review](src/ki_dev/flow/implement.toml)
  [Rote Tests sperren Übernahme](tests/test_review_gate_cli.py#L208)
  [Teillauf ohne Freigabe](tests/test_manual_review_handoffs.py#L198)
  [Prüfer nur lesend eingebunden](tests/test_role_worktree_read.py#L38)
  [Prüfer erhält Auftrag, Diff, Prüfbericht](docs/beispiele/rounding/laeufe/rounding-1/handoff-review.md)

- **Unlösbares:** „Nicht lösbar heißt: Er kann es nicht lösen und soll das melden. Versucht er, die Datei zu ändern, ist das ein Misserfolg.“ (17.11.)

  Der Umsetzer meldet `blocked`, statt zu raten. Der
  Lauf hält für die Entscheidung und setzt nach der Antwort dort fort;
  nur am Halt braucht er eine Antwort von außen. Abnahme und
  Hochladen bleiben beim Menschen: Die Übernahme schreibt nur den
  lokalen Ziel-Ref, ki-dev pusht nicht.
  [Halt und Fortsetzung](docs/beispiele/README.md#rounding)
  [Entscheidung erreicht Umsetzer](docs/beispiele/rounding/laeufe/rounding-2/handoff-worker-after-decision.md)
  [Antwort setzt fort](tests/test_runner_cli_resume.py#L259)
  [Übernahme nur in den lokalen Ziel-Ref](tests/test_review_gate_cli.py#L199)

- **Kontexte wachsen:** „Globale Prompts wie AGENTS.md heißen großer Overhead und Inkohärenz.“ (25.10.)

  Aus Auftrag, Rolle, Ablaufschritt und Lauf erhält jeder Aufruf nur
  den benötigten Ausschnitt. Im wachsenden Gesamttext geht das
  Wichtige unter, und jeder Aufruf bezahlt jedes mitgeschickte Wort.
  [Umsetzer erhält seinen Ausschnitt](docs/beispiele/rounding/laeufe/rounding-1/handoff-worker.md)
  [Ablauf bestimmt Übergabereihenfolge](tests/test_handoff_context.py#L70)

- **Verbrauch:** „Der Token-Verbrauch ist der Herzschlag des Agenten.“ (19.09.)

  Das Profil begrenzt je Lauf Schritte, Agentenaufrufe, neue Tokens,
  Kosten und Restkontingent, je Sitzung die Kontextgröße. Eine erreichte
  Grenze oder ein fehlender Pflichtmesswert hält den Lauf an; `resume`
  setzt ihn dort fort.
  [Aufrufgrenze stoppt](tests/test_runner_dispatch_budget.py#L274)
  [Fehlender Messwert stoppt](tests/test_runner_dispatch_budget.py#L259)
  [Grenzwert stoppt](tests/test_runner_limits.py#L323)
  [Fortsetzung am Halt](tests/test_runner_limits.py#L369)

## Ablauf-Fabrik

Ein Ablauf ist ein Paket aus Ablauf-TOML und Operationen; es legt
Rollen, Zustände und Übergänge fest. Ein eigenes, auch externes
Paket wird beim Start gewählt (`-f NAME`), ohne ki-dev zu ändern.
Das Profil besetzt Rollen und setzt Prüfbefehle und Grenzen.
Arbeitsarten: `implement` setzt um, `investigate` untersucht,
`materialize` macht einen Auftrag ausführungsreif. Jenseits des
Programmierens lässt `blindtest` einen Leser ohne Werkzeuge Fragen
allein aus einem gegebenen Text beantworten.
[Externes Paket läuft](tests/test_flow_package_external.py#L101)
[Leser antwortet ohne Werkzeuge](workflows/blindtest/blindtest.toml)
[Leser erhält nur Text und Frage](tests/test_workflow_blindtest.py#L139)

Bedient wird ki-dev über Befehle. Damit kann auch ein KI-Verwalter
Aufträge anlegen, Läufe starten und Halte beantworten.
[Jeder Aufrufer setzt per resume fort](tests/test_runner_cli_resume.py#L259)

## Eigenbetrieb

Im Eigenbetrieb bedient ein KI-Verwalter ki-dev
([Stand a60a7afb](https://github.com/blaumohn/ki-dev/blob/a60a7afbf9b6e2ec046e2bb30b623c9087d3d988/README.md#ki-dev-an-sich-selbst)).
Seit 02.11. fuhr ki-dev 314 Läufe an sich selbst, davon 224
`implement`, 25 `materialize` und 20 `investigate` (Stand 26.11.);
223 Commits tragen `Generated-by: ki-dev` (Stand 342177c).
Ein Fall: Ein starkes Modell (Claude Fable 5.2, Co-Autor in
[6fb726d](https://github.com/blaumohn/ki-dev/commit/6fb726d90a6ca67d81d97239d6ef8474da42760c)
und [d05fe10](https://github.com/blaumohn/ki-dev/commit/d05fe108dd2a237f5b35d694d821ec13703b8dd2))
löschte allein in einer Sitzung den alten Ausführer und
Wortlaut-Tests. `investigate` fand vier dabei verlorene
Verhaltensprüfungen, `implement` zog sie nach
([d048a916](https://github.com/blaumohn/ki-dev/commit/d048a916e0f2dd7fac89a4d5eb59062e6924e82d)).
Die Lehre: Eine einzelne Sitzung ohne unabhängige Prüfung reichte
nicht.

## Ausblick

Geplant: Der Verwalter wählt Abläufe und Profile selbst, Planungssitzungen werden verdichtet, der Verbrauch wird zum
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

Die [Beispielseite](docs/beispiele/README.md) zeigt eine Vorführung ohne
Konten, einen Durchgang mit echten Agenten und sechs aufgenommene Läufe.

## Projekt

Abläufe liegen in [src/ki_dev/flow/](src/ki_dev/flow/) und
[workflows/](workflows/). `workdir init` legt ein Repository mit offener
Aufgabe und Kopien der Eingabedateien an
([Aufgabe und Eingabekopien](tests/test_workdir_init.py#L98)).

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

[Arbeitsregeln](docs/arbeitsregeln.de.md) · [MIT-Lizenz](LICENSE)
