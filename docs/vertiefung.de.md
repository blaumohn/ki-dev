[← README](../README.md) · [English](vertiefung.en.md)

# Vertiefung zum Minimalbeispiel

Diese Seite vertieft das [Minimalbeispiel](beispiele/halt-bei-widerspruch.de.md#überblick):
wie der Ablauf festgelegt ist, was ein Lauf protokolliert und wie die Teile
von ki-dev zusammenarbeiten. Die Befehle setzen die
[Einrichtung](../README.md#1-einrichten) voraus.

## Inhalt

<!-- readme-inhalt -->

- [Demo ohne Modellzugang](#demo-ohne-modellzugang)
- [Ablaufregeln](#ablaufregeln)
- [Ereignisprotokoll](#ereignisprotokoll)
- [Architektur](#architektur)
- [Entwurfsentscheidung](#entwurfsentscheidung)
- [Weiteres Beispiel: Planung](#weiteres-beispiel-planung)
- [Betriebsinstallation für Entwicklungsläufe](#betriebsinstallation-für-entwicklungsläufe)

<!-- /readme-inhalt -->

## Demo ohne Modellzugang

<!-- readme-script: readme-scripts/8-demo.sh -->
Im ki-dev-Klon nach der [Einrichtung](../README.md#1-einrichten). Die Demo
führt einen eigenen Auftrag mit vorgegebenen Antworten aus, ohne
Modellzugang: Ein Platzhalter ergänzt `MOCK.md`, das Review verlangt
eine Korrektur und akzeptiert Runde 2.

```bash
make demo
```

<p align="right"><sub>✓ Im leeren Container ausgeführt · <a href="../tests/readme/test_8_demo.sh">Test</a></sub></p>

```text
Demo-Verlauf (Platzhalter-Agenten mit vorgegebenen Antworten):
Lauf demo: passed nach 2 Runden
  Runde 1  Umsetzer  geändert: MOCK.md
  Runde 1  Review    fix (AC1): vorgegebene Antwort
                     fake_only: nichts gefunden
                     invalid_input: nichts gefunden
                     open_notes: nichts gefunden
  Runde 2  Umsetzer  geändert: MOCK.md
  Runde 2  Review    PASS
                     fake_only: nichts gefunden
                     invalid_input: nichts gefunden
                     open_notes: nichts gefunden
  Abschluss          Fast-forward integriert
Datei auf main: ziel/MOCK.md
  Runde 1
  Runde 2
```

Der Verlauf kommt von `ki-dev -f implement history`, wie in
[Schritt 6](beispiele/halt-bei-widerspruch.de.md#6-ergebnis-ansehen) des Minimalbeispiels. Im
ausgegebenen Laufverzeichnis liegen Protokoll und Zwischenstände. Die
Demo zeigt die Steuerung mit vorgegebenen Antworten; was ein Agent
leistet, zeigt der Lauf im Minimalbeispiel.
<!-- /readme-script -->

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

## Ablaufregeln

`implement` ist bereits enthalten. Seine Rollen heißen `worker` (Umsetzer)
und `review` (Reviewer). Der Ablauf definiert unter `[roles.NAME]` die
Rechte (`beads`, `worktree`) und den Verbrauchszweck (`purpose`, Standard
`implementation`). Das Profil besetzt die Rollen und darf Rechte nur
einschränken. Namen, Phasenart und Verbrauchszweck erteilen keine Rechte.
Ein Ausschnitt aus
[`implement.toml`](../src/ki_dev/flow/implement.toml):

```toml
[phase.role]
write = "worker"
review = "review"
correction = "worker"
```

**Der Ablauf bestimmt die Reaktion auf eine Antwort.** Zum Beispiel führt
`fix` zurück zur Umsetzung, solange noch eine Runde übrig ist.
`changes_rounds = 2` im [Profil](beispiele/halt-bei-widerspruch.de.md#3-profil-speichern) erlaubt bis zu zwei
Korrekturrunden nach der ersten Umsetzung.
Ein [Test des Zustandsraums](../tests/test_flow_review.py) prüft,
dass jede Schleife in `implement` bis zum nächsten Halt begrenzt ist.

<details>
<summary>Die Korrekturschleife in TOML</summary>

```toml
[[pattern.review_core.transition]]
source = "review"
event = "fix"
target = "review"
cond = ["!rounds_left"]
actions = ["note_verdict"]
escalation = "changes_rounds_exhausted"

[[pattern.review_core.transition]]
source = "review"
event = "fix"
target = "correction"
cond = ["rounds_left", "attempts_left"]
actions = ["note_verdict", "count_round", "count_attempt"]
```

Die erste passende Transition gilt. Bedingungen wie `rounds_left`
und Aktionen wie `count_round` sind
[Python im Ablaufpaket](../src/ki_dev/flow_ops/review/model.py).
[python-statemachine](https://python-statemachine.readthedocs.io/)
führt die Zustandsmaschine aus.

</details>

**Eigene Abläufe:** Rollen und Übergänge definierst du in TOML, fachliche
Operationen in Python. Ein Paketverzeichnis wird über `KI_DEV_FLOW_PATH`
geladen. [Paket anlegen](ablaufpakete.de.md#paket-außerhalb-des-gerüsts)

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

## Ereignisprotokoll

ki-dev speichert Übergänge und Zwischenstände im Laufverzeichnis. Damit
lässt sich etwa prüfen, warum ein Auftrag erneut beim Umsetzer gelandet ist.

Der bisherige Agentenausführer bleibt bis ige.6.4.13 aktiv.
Im [Protokoll eines Demo-Laufs](beispiele/demo-lauf.events.jsonl)
steht dafür in Zeile 16, hier auf die entscheidenden Felder gekürzt:

```json
{"state": "controller_step", "event": "fix",
 "target": "worker_step_prepare", "adapter": "mock"}
```

Das Review (`controller_step`) hat `fix` geliefert; ki-dev wechselt zur
Vorbereitung der nächsten Umsetzung (`worker_step_prepare`).
[Alle Protokollfelder](ausfuehrer.de.md#ereignisprotokoll-je-übergang)

<details>
<summary>Implement-Ablauf als Zustandsdiagramm</summary>

Aus `ki-dev flow show implement --without-escalations` erzeugt.
Grenz- und Schutzhalte sind in dieser Ansicht ausgeblendet.

<!-- ki-dev flow show implement --without-escalations -->
```mermaid
stateDiagram-v2
    direction LR
    state "implement.review" as implement__review
    state "implement.correction" as implement__correction
    state "implement.decision" as implement__decision
    state "implement.blocked" as implement__blocked
    state "implement.preflight" as implement__preflight
    state "implement.freeze" as implement__freeze
    state "implement.finalize_history" as implement__finalize_history
    state "implement.verify" as implement__verify
    state "implement.integrate" as implement__integrate
    state "implement.verify_drift" as implement__verify_drift
    state "implement.rebase" as implement__rebase
    state "implement.rebase_checks" as implement__rebase_checks
    [*] --> implement
    implement__blocked --> finished: accept
    implement__blocked --> implement: correct / count_round, count_attempt, reset_failed_corrections, authorize_write
    implement --> implement__blocked: blocked
    implement__correction --> implement__blocked: blocked
    implement --> implement: hold [write_authorized] / clear_write_authorization
    implement --> implement: hold [!write_authorized, attempts_left] / count_attempt
    implement__review --> implement__correction: fix [rounds_left, attempts_left] / note_verdict, count_round, count_failed_correction, count_attempt
    implement__review --> implement__decision: answer
    implement --> implement: answer / count_attempt
    implement__review --> source: source / note_verdict
    implement__review --> implement__decision: decision / note_verdict
    implement__decision --> finished: accept
    implement__decision --> implement__correction: correct / count_round, count_attempt, reset_failed_corrections
    implement__decision --> source: source
    implement --> implement__preflight: done
    implement__correction --> implement__preflight: done
    implement__preflight --> implement__review: checks_passed
    implement__preflight --> implement__review: checks_partial
    implement__preflight --> implement__correction: checks_empty [rounds_left, attempts_left] / count_round, count_attempt
    implement__preflight --> implement__correction: answer / count_attempt
    implement__preflight --> implement__correction: checks_failed [attempts_left] / count_attempt
    implement__review --> implement__freeze: PASS [full_checks] / note_verdict
    implement__freeze --> implement__finalize_history: frozen [!beads_accepted]
    implement__freeze --> implement__preflight: frozen [run_bead_changed] / clear_beads_changes
    implement__freeze --> implement__freeze: frozen [beads_accepted, !run_bead_changed] / clear_beads_changes
    implement__freeze --> error: finalization_error
    implement__finalize_history --> implement__verify: history_finalized
    implement__finalize_history --> error: finalization_error
    implement__verify --> implement__integrate: final_ok
    implement__verify --> error: finalization_error
    implement__integrate --> finished: integrated
    implement__integrate --> error: finalization_error
    implement__verify_drift --> implement__rebase: reverify / note_reverify
    implement__rebase --> implement__rebase_checks: rebased
    implement__rebase --> implement__preflight: rebased_overlap
    implement__rebase --> error: finalization_error
    implement__rebase_checks --> implement__freeze: checks_passed [full_checks]
    implement__decision --> implement__freeze: approve [full_checks]
    source --> finished: imported
    finished --> [*]
    error --> [*]
```

</details>

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

## Architektur

**Ablauf → Runner → Operation → Executor:** Der Ablauf legt den nächsten
Schritt fest, der Runner führt ihn aus und sichert das Ergebnis. Eine
Operation erledigt die Arbeit, etwa eine Übergabe an eine Agentensitzung
über den Executor.

Die Kästen zeigen diese Steuerung. Die Zeilen **Paket** und **Gerüst**
zeigen, wo der Code hingehört: Fachliches ins Ablaufpaket, gemeinsame
Mechanik ins Gerüst. [Der Schichtentest](../tests/test_schichten.py) prüft,
dass der gemeinsame Kern keine Ablauf- oder Rollennamen kennt.

<!-- architecture-sketch -->
```text
 ◇ Bead-Graph-Durchgang   wählt den nächsten Vorgang; heute der Mensch
 ◇ Ablaufkette            verbindet Abläufe; heute von Hand

┌─ Ablauf ──────────────────────────────────────────┐
│ Paket   Zustände, Kanten, Rollen, Op je Zustand   │  Regeln
│         Wächter, Aktionen: Python, nur Laufdaten  │
│ Gerüst  Muster: Review-Muster und Varianten       │
└─────────────────────────┬─────────────────────▲───┘
                          │ Op des Zustands     │ Ereignis
┌─ Runner ────────────────▼─────────────────────┴───┐
│ Gerüst  run.toml: Halt, Wiederholung, Schutz      │  Schritt 4
│         Wächter: Messwert gegen Grenzwert         │
└─────────────────────────┬─────────────────────▲───┘
                          │ startet die Op      │ Ergebnis
┌─ Wirkung ───────────────▼─────────────────────┴───┐
│ Paket   eigene Ops, Rollenvorlagen                │
│ Gerüst  Ops-Katalog: Vorlauf, Git-Abschluss       │
│         Übergabe: Vorlage + Bausteine aus Bead    │
└─────────────────────────┬─────────────────────▲───┘
                          │ Übergabe            │ Antwort
┌─ Executor ──────────────▼─────────────────────┴───┐
│ Gerüst  claude · codex · manual · inbox · mock    │  Schritt 4
│         misst Kontext, Kontingent, Budget         │
└─────────────────────────┬─────────────────────▲───┘
                          ▼                     │
                       Agent oder Mensch ───────┘

 Eingabe je Lauf: Auftrag (Schritt 2) · dazu gewählt: Profil (Schritt 3)
```

| Ebene | Quellen |
|---|---|
| Ablauf | [implement.toml](../src/ki_dev/flow/implement.toml), [Review-Muster](../src/ki_dev/flow/patterns/review.toml) |
| Runner | [run.toml](../src/ki_dev/runner/run.toml) |
| Wirkung | [Paket-Ops](../src/ki_dev/flow_ops/implement/ops.py), [gemeinsame Ops](../src/ki_dev/ops), [Übergaben](ablaufpakete.de.md#parametrisierte-übergaben) |
| Executor | [Anbindungen und Messungen](../src/ki_dev/adapter/executors.toml) |

Die Skizze zeigt die Architektur von V1, wie sie
[vereinbart](ausfuehrer-luecken.de.md#schichten-und-orte) ist; ◇ ist
geplant. Bis V1 fehlt außerdem: `implement` läuft heute über einen
eigenen Ausführer statt über den Runner, und eigene Abläufe trägt ein
Mensch mit `ki-dev step` weiter ([Stand](../README.md#stand)).
<!-- bead: ige.6.4.13 5ch.4 cak -->

| Begriff | Aufgabe im Beispiel |
|---|---|
| Rolle | Aufgabe und Rechte im Ablauf; bei `implement`: `worker` setzt um, `review` prüft. Das Profil besetzt beide und darf Rechte nur einschränken. |
| Operation (Op) | Führt Arbeit aus, z. B. Review oder Git-Abschluss; liefert ein Ereignis. |
| Wächter / Aktion | Prüft / ändert Laufdaten beim Übergang, z. B. den Rundenzähler. |
| Mensch | Trägt bei `manual` Übergaben weiter; entscheidet bei einem Entscheidungshalt. |

[Paketformat und Bindungen](ablaufpakete.de.md) ·
[Runner, Profile und Executoren](ausfuehrer.de.md)

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

## Entwurfsentscheidung

Siehe [Entwurfsentscheidung](entwurfsentscheidung.de.md).

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

## Weiteres Beispiel: Planung

Mit `map` lässt sich eine Sammlung von Notizen in Anforderungen überführen:

1. Ein Agent kartiert die Notizen.
2. Ein Reviewer prüft Vollständigkeit und Quellenbezug.
3. `fix` führt zur Korrektur, `PASS` beendet den Ablauf.

`map`, `graph` und `materialize` verwenden dafür das gemeinsame
[Review-Muster](../src/ki_dev/flow/patterns/review.toml).
`map` belegt dessen Rollen so ([`map.toml`](../src/ki_dev/flow/map.toml), gekürzt):

```toml
pattern_catalog = ["ki_dev:review"]   # Muster und seine Ops aus dem Gerüst
start = "map"

[[phase]]
id = "map"
use = "write_review"                  # Schreiben und Review
next = "finished"

[phase.role]                          # Zuordnung der Turns zu Ablaufrollen
write = "worker"
review = "review"
correction = "worker"
```

**Von Hand ausprobieren:** Die folgenden Befehle geben eine Übergabe aus
und verarbeiten danach ein vorgegebenes Review-Urteil. Sie zeigen, wie der
Befund „Abschnitt 2 fehlt“ zur Korrektur führt. Eine vollständige Kartierung
erfordert die Arbeit eines Agenten oder Menschen zwischen diesen Schritten.

<!-- readme-script: readme-scripts/6-map-step.sh -->
Für dieses separate Beispiel im ki-dev-Klon beginnen
([Einrichtung](../README.md#1-einrichten)); ki-dev und bd sind im PATH:

```bash
POLICIES="$PWD/docs/policies"  # Leitlinien für Übergaben
cd "$(mktemp -d "${TMPDIR:-/tmp}/ki-dev.XXXXXX")" && git init -q  # Wegwerf-Repo mit Beads-Projekt
bd init --quiet --prefix calc --stealth --non-interactive
mkdir docs && cp -r "$POLICIES" docs/
mkdir -p .ki-dev
cat >.ki-dev/config.toml <<'EOF'
[guidelines]
sources = [
  { yaml = "docs/policies/programmierleitlinie.de.yaml", document = "docs/programmierleitlinie.de.md" },
  { yaml = "docs/policies/technikleitlinie.de.yaml", document = "docs/technikleitlinie.de.md" },
  { yaml = "docs/policies/arbeitsregeln.de.yaml", document = "docs/arbeitsregeln.de.md" },
]
EOF
cat >notes.md <<'EOF'
1. add(2, 3) should return 5.
2. add(-1, 1) should return 0.
EOF
BEAD="$(bd create "Map the notes on add()" \
  --description "Source map of notes.md" \
  --acceptance "1. Every section of notes.md is mapped" \
  --metadata '{"handoff": {"source_refs": ["notes.md"]}}' \
  --silent)"  # Kartierungsauftrag mit Quelle
cat >verdict.json <<'EOF'  # Urteil des Reviews als Datei
{"event": "fix", "detail": "Section 2 is not mapped",
 "requirement_ref": "AC1"}
EOF
ki-dev flow show map            # Ablauf als Mermaid
ki-dev -f map step "$BEAD" map  # Übergabe an den Kartierungsagenten
ki-dev -f map step "$BEAD" map.review map.review=verdict.json
```

<p align="right"><sub>✓ Im leeren Container ausgeführt · <a href="../tests/readme/test_6_map_step.sh">Test</a></sub></p>

```text
Empfänger: Umsetzer (bisherige Sitzung)

Review-Befund (fix, CHANGES, AC1): Section 2 is not mapped
Bitte beheben. Melde anschließend nur zurück, was aus Diff und Prüfergebnissen nicht hervorgeht, etwa offene Entscheidungen oder Hindernisse.

Zum Schluss genau ein JSON-Objekt: {} oder {"feedback": "…"} (done); bei fehlender Voraussetzung oder nötigen Änderungen, die der Auftrag nicht nennt: {"event": "blocked", "feedback": "…"} melden und aufhören. feedback nur, was aus Diff und Prüfergebnissen nicht hervorgeht (offene Entscheidungen, Hindernisse); sonst {}. Der Mensch gibt es als Antwort dieses Zustands an ki-dev weiter.

Hinweis für den Menschen: Zustand map.review; Folgeschritte laut map.toml (Adapter manual, du trägst sie weiter):
- fix → map.correction: Befunde an den Kartierungsagenten (bisherige Sitzung)
```

Der zweite `step` liest das Urteil `fix` aus `verdict.json` und gibt die
Übergabe an die Korrektur aus, oben ohne die Zeile mit der Bead-ID.
<!-- /readme-script -->

<details>
<summary>Map-Ablauf als Zustandsdiagramm</summary>

Aus `ki-dev flow show map` erzeugt.

<!-- ki-dev flow show map -->
```mermaid
stateDiagram-v2
    direction LR
    state "map.review" as map__review
    state "map.correction" as map__correction
    state "map.decision" as map__decision
    state "map.blocked" as map__blocked
    [*] --> map
    map__blocked --> finished: accept
    map__blocked --> map: correct / count_round, count_attempt, reset_failed_corrections, authorize_write
    map --> map__blocked: blocked
    map__correction --> map__blocked: blocked
    map --> map: hold [write_authorized] / clear_write_authorization
    map --> map: hold [!write_authorized, !attempts_left]
    map --> map: hold [!write_authorized, attempts_left] / count_attempt
    map__review --> map__review: fix [changes_refused] / note_verdict, note_changes_refused
    map__review --> map__review: fix [stagnation] / note_verdict, note_stagnation
    map__review --> map__review: fix [!rounds_left] / note_verdict
    map__review --> map__review: fix [rounds_left, !attempts_left] / note_verdict
    map__review --> map__correction: fix [rounds_left, attempts_left] / note_verdict, count_round, count_failed_correction, count_attempt
    map__review --> map__decision: answer
    map --> map: answer / count_attempt
    map__review --> source: source / note_verdict
    map__review --> map__decision: decision / note_verdict
    map__decision --> finished: accept
    map__decision --> map__correction: correct / count_round, count_attempt, reset_failed_corrections
    map__decision --> source: source
    map --> map__review: done
    map__correction --> map__review: done
    map__review --> finished: PASS / note_verdict
    source --> finished: imported
    finished --> [*]
```

</details>

Die [Diagrammprüfung](../tests/test_flow_diagram.py) vergleicht beide
Zustandsdiagramme mit ihren TOML-Quellen.
[Übergaben mit step](step.de.md)

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

## Betriebsinstallation für Entwicklungsläufe

<!-- readme-script: readme-scripts/2-runtime.sh -->
Wer ki-dev mit ki-dev weiterentwickelt, installiert es getrennt vom
Quellbaum, ebenfalls im Ordner `ki-dev`; vor einem Update laufende Läufe
abschließen ([Details](self-development.de.md)).

```bash
make setup-runtime                    # venv + ~/.local/bin/ki-dev
export PATH="$HOME/.local/bin:$PATH"
ki-dev --help
```

<p align="right"><sub>✓ Im leeren Container ausgeführt · <a href="../tests/readme/test_2_runtime.sh">Test</a></sub></p>
<!-- /readme-script -->
