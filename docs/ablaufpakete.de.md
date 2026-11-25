---
layout: page
title: Bindungen, Ops-Katalog und gemeinsame Muster
permalink: /de/ablaufpakete/
---

Ein Ablauf (`flow/*.toml`) bestimmt, wann gearbeitet wird und wie es
danach weitergeht. Die Arbeit selbst steht einmal in Python im
Ops-Katalog. Der Ausführer startet Operationen, speichert ihre Ergebnisse
und setzt Läufe fort.

| Schicht | Aufgabe | Ort |
|---|---|---|
| Ablauf | Zustände, Kanten, Bindungen `[op.*]` | `flow/map.toml`, `flow/implement.toml` |
| Gemeinsame Muster | wiederkehrende Abschnitte | `flow/patterns/review.toml` |
| Ops-Katalog | Arbeit, Eingabeaufbereitung, Ergebnisdeutung | `ops/checks`, `ops/git`, `flow_ops/review/` (Ops des Review-Musters) |
| Ausführer | Op starten, Ergebnis sichern, Ereignis senden | `runner/` |

## Gerüst und Paket

Das **Gerüst** ist Mechanik: Kern (`fsm.py`, `flow/model.py`),
Lauf-Maschine `runner/run.toml` mit ihren Ops, Ausführer, gemeinsame
Ops (`ops/`), Übergaben (`runner/turns.py`), Adapter und Executoren
(`adapter/executors.toml`). Es kennt keine Rollen- und Phasennamen.
Ein **Paket** enthält den Ablauf als TOML und seine eigenen Ops. Mit
`ops = "./NAME"` bindet der Ablauf `NAME.py` neben seiner TOML-Datei ein.
Das **Profil** konfiguriert den einzelnen Lauf, etwa Arbeitsordner und
Executor je Rolle. Beim Start wird es separat übergeben.

```text
Gerüst sieht:  state="s7", op="op3" → event="e2", executor="claude"
Paket meint:   implement.review, checks → checks_passed, reviewer → claude
```

Abhängigkeit nur Paket → Gerüst. Gemeinsame Teile wie das Review-Muster
mit Vokabular und Befundklassen liegen einmal im Katalog
(`flow/patterns/`). Der Schichtentest (`tests/test_schichten.py`) weist
Ablauf-, Phasen- und Rollennamen als Literale in `runner/`, `ops/` und
`handoff/` ab. `runner/*` importiert weder `ki_dev.handoff` noch
`ki_dev.ops` noch `ki_dev.flow_ops`; die Verdrahtung in `runner/cli.py`
ist die Ausnahme.

### Rollen und Rechte

Der Ablauf definiert Rollen unter `[roles.NAME]`. `beads` (`none`, `read`,
`write`) und `worktree` (`read`, `write`) sind Pflichtfelder. `purpose`
ordnet Verbrauch zu: `implementation` ist der Standard, `review` der
Prüfzweck. Der Zweck und die Phasenart erteilen keine Rechte.

Das Profil besetzt diese Rollen mit Executoren. `access_profile` begrenzt
den Dateizugriff zusätzlich und kann Rollenrechte nur einschränken;
einzige Ausnahme ist `host` ([Profil und Start](ausfuehrer.de.md#profil-und-start)).
`worker` und `review` sind Beispiele aus den mitgelieferten Abläufen;
eigene Abläufe dürfen eigene Rollennamen definieren.

Die Schlüssel unter `roles` in `docs/policies/*.yaml` sind dagegen
Turn-IDs für die Leitlinienauswahl (etwa `implement.write`), keine
Ablaufrollen wie `worker`.

### Paket außerhalb des Gerüsts

Ein Paket liegt als eigenes Verzeichnis (eigenes Git-Repo) im Suchpfad
`KI_DEV_FLOW_PATH`. Alles Paketeigene gilt relativ zur Ablaufdatei;
Teile des Gerüsts nennt der Ablauf mit Quelle. Einen Rückfall vom Paket
auf das Gerüst gibt es nicht, Fehlendes ist ein Ladefehler.

| Teil | Paket (relativ zur Ablaufdatei) | Gerüst |
|---|---|---|
| Ops | `ops = "./implement/commands"` | `ops = "ki_dev.flow_ops.review"` |
| Muster | `pattern_catalog = ["./muster/meins"]` | `pattern_catalog = ["ki_dev:review"]` |
| Vorlagen | `templates/<satz>/<name>.txt` | gemeinsame Texte `flow/templates/turns/` |

Ein minimales Paket braucht kein eigenes Python. Das folgende Beispiel
entspricht `tests/test_flow_package_external.py`: Der Test legt diese
Dateien in einem temporären Paketordner an und prüft sowohl die
gerenderte Übergabe als auch einen Mock-Lauf bis `finished` (mit temporärem Git-Repo und
`StaticFinalizer`).

```text
pakete/
  implement.toml
  templates/external/
    write.txt
    review.txt
    decision-other.txt
    decision-changes.txt
    write-decision.txt
    write-again.txt
```

`implement.toml` verwendet die Review-Topologie des Gerüsts und dessen
Paketbefehle; PASS führt direkt nach `finished`, ohne Git-Finalisierung:

```toml
name = "implement"
ops = "ki_dev.runner.cli"
templates = "external"
pattern_catalog = ["ki_dev:review"]
start = "implement"

[roles.worker]
beads = "none"
worktree = "write"

[roles.review]
beads = "none"
worktree = "read"

[[phase]]
id = "implement"
use = "write_review"
next = "finished"

[phase.template]
write = "write"
review = "review"
again = "review"

[phase.role]
write = "worker"
review = "review"
correction = "worker"
```

`templates/external/write.txt`:

```text
Paketvorlage außerhalb des Gerüsts: ${bead}

${answer_done}
```

`templates/external/review.txt` (auch für erneute Reviews):

```text
Paketprüfung: ${bead}

${answer}
```

Das Muster benötigt außerdem `templates/external/decision-other.txt`
und `templates/external/decision-changes.txt` für seine Übergaben:

```text
Entscheidung: ${bead}
```

```text
Korrektur: ${bead}

${answer_done}
```

Für Schreibblockaden gehört außerdem
`templates/external/write-decision.txt` zum Muster. Die Rückmeldung und
die möglichen Entscheidungen ergänzt der Kontext des Blockadezustands:

```text
Schreibblockade: ${bead}
```

Nach `correct` führt `templates/external/write-again.txt` in die
bisherige Schreibsitzung zurück. Der Kontext ergänzt den Hinweis auf
die Entscheidung im Bead:

```text
Schreiben fortsetzen: ${bead}

${answer_done}
```

Aufruf außerhalb des Paketordners:

```sh
KI_DEV_FLOW_PATH=/pfad/zu/pakete ki-dev -f implement start BEAD \
  --profile mock.toml
```

Für den Lauf enthält `mock.toml` ein Profil mit `worker` und `review`
(jeweils `executor = "mock"`): Der Worker antwortet `{}`, das Review
`{"event":"PASS","detail":"","requirement_ref":null}`.
`workdir` und `[finalization]` bleiben Pflichtfelder des Laufprofils,
ebenso die Einschränkung des Dateizugriffs `access_profile` (Ausnahme
`host`: [Profil und Start](ausfuehrer.de.md#profil-und-start)); den
Test-Finalizer setzt ausschließlich der Test ein.
Die Suchreihenfolge ist lokale Ablaufdatei, `KI_DEV_FLOW_PATH`, Gerüst.
Im Agent-Container [setzt Compose den Suchpfad](../docker/agent/README.md#ablaufpakete-ki_dev_flow_path).
Fehlt ein Ablauf mit einem ausschließlich im Paket vorhandenen Namen,
meldet die CLI „Ablauf NAME nicht gefunden“.

Bestimmt ein Paket Deutung und Übergaben selbst, liefert es im
Ops-Verzeichnis (`ops = "./zaehlen"`) neben `commands` aus
`ki_dev.runner.cli` die Funktion `package_ops(flow)`. `tests/test_flow_package_own_ops.py`
fährt so ein Paket mit eigenen Zuständen ohne Muster bis `finished`:
Die Rolle `reader` bearbeitet drei Aufträge nacheinander, `read` prüft
die Antwort am Antwortschema des Pakets, `subject` setzt den
Auftragstext der Übergabe, die Katalogoperation `count.advance` wählt
das Ereignis `open` (nächster Auftrag) oder `done`:

```python
    def read(self, _call, handoff, raw):
        answer = json.loads(raw)
        if not Draft202012Validator(ANSWER).is_valid(answer):
            raise AnswerError(f"Antwort in {handoff.state} ungültig")
        values = [*handoff.data.get("values", []), answer["wert"]]
        return {"values": values}, "answered"

    def subject(self, base, data, _path):
        task = data["tasks"][len(data.get("values", []))]
        return replace(base, reading_hint=task)

    def review(self, _state):
        return False


def _advance(tasks, values):
    return {"event": "open" if len(values) < len(tasks) else "done"}


def package_ops(_flow):
    return CountOps()
```

Die Abläufe unter `src/ki_dev/flow/` liegen noch im Gerüst-Paket; Ziel
ist ein eigenes Repo je Paket ([Stand](../README.md#stand)).

### Paket mit eigener Operation

Das Paket-Modul enthält Funktionen und optional `PLUG`.
`[op.NAME] do = "FUNKTION"` bindet eine dieser Funktionen als Operation.

Fehlt `package_ops` im Paket-Modul, liefert das Gerüst die Befehle `start`,
`resume`, `status` und `history`, das Laufmodell, leere Ablaufgrenzen und
die Standard-Deutung einer Antwort
(JSON-Objekt mit `event`, einem Ereignis, das aus dem Zustand
hinausführt). Ein Paket, das `package_ops(flow)` selbst liefert, bleibt
dabei unverändert.

Die Funktion erhält einen Kontext mit `workdir` (Arbeitsordner des
Laufs) und `inputs` (die Eingaben ihrer Bindung nach Namen). Sie gibt
den Namen eines Ereignisses zurück oder ein Objekt mit `event` und
weiteren Laufdaten. Ein `do` ohne Punkt nennt eine Funktion des Moduls;
ein `do` mit Punkt nennt eine Katalogoperation des Musterkatalogs
(z. B. `checks.preflight`). Fehlt die Funktion, endet das Laden mit
Paketpfad und Name.

`params` in `[op.NAME]` legt die Startwerte einer Paketfunktion fest.
Das Feld ist nur für Bindungen von Paketfunktionen zulässig. Eine
Katalogbindung mit `params` führt zu einem Ladefehler mit Ablauf und Op.
Die Funktion liest die wirksamen Werte über `ctx.params`. Ohne Startwerte
ist das Mapping leer.

```toml
[op.score]
do = "score"
input = []
output = "score"
events = ["scored"]
params = { threshold = 0.80, sample_size = 50 }
```

Das Profil kann einzelne Startwerte für den Lauf überschreiben:

```toml
[params.score]
threshold = 0.87
```

Damit erhält die Funktion `threshold = 0.87` und `sample_size = 50`.
Startwerte können Zeichenketten, Zahlen oder Wahrheitswerte sein. Ein
Profilwert muss denselben Typ haben wie der Startwert. Für eine
Kommazahl ist auch eine ganze Zahl zulässig. Unbekannte Operationen,
fehlende Startwerte und falsche Typen führen vor dem Lauf zu einem
Profilfehler mit Op und Schlüssel. `status` zeigt unter `params` die
Profilwerte je Operation. Katalogoperationen erhalten ihre deklarierten
Eingaben über `input`.

Neben einem Muster des Gerüsts (`pattern_catalog = ["ki_dev:review"]`)
ergänzt `[vocabulary]` des Ablaufs das Vokabular des Musters um eigene
Namen (etwa die Zustandsart `machine` für einen eigenen Zustand). Ein
Name, den das Muster schon führt, ist ein Ladefehler.

#### Antwortfelder eines Turns als Laufdaten

Im Standard-Paketvertrag akzeptiert ein Turn ohne `answer_schema` nur
`event`. Mit `answer_schema` am Turn-Zustand deklariert das Ablauf-TOML
weitere Felder als JSON Schema (Draft 2020-12). `event` ist immer
Pflicht und ergibt sich aus den ausgehenden Kanten. Zusätzliche Felder
müssen vom Schema zugelassen sein.

```toml
[op.save]
do = "save"
input = ["summary", "count"]
output = "saved"
success = "done"
params = { prefix = "Ergebnis" }

[[state]]
id = "read"
kind = "work"
operation = [{ do = "turn", template = "read", role = "reader" }]

[state.answer_schema]
required = ["summary", "count"]

[state.answer_schema.properties]
summary = { type = "string", minLength = 1 }
count = { type = "integer", minimum = 0 }
```

Bei einem Ablauf mit `[statechart]` steht dieselbe Deklaration unter
`[state.read.answer_schema]`. Führt die Kante für `answered` zum
Zustand mit der Operation `save`, liefert die Antwort
`{"event":"answered","summary":"Drei Funde","count":3}` die Laufdaten
`summary` und `count`. Die Bindung reicht sie an `ctx.inputs` weiter.
`ctx.params` enthält die wirksamen Parameter der Bindung.

```python
def save(ctx):
    return {
        "summary": ctx.inputs["summary"],
        "count": ctx.inputs["count"],
        "prefix": ctx.params["prefix"],
    }
```

Bei einem fehlenden Pflichtfeld oder einem falschen Typ nennt der
Protokollfehler den Feldpfad im nächsten Aufruf. Sind
`protocol_attempts` ausgeschöpft, hält der Lauf im Turn-Zustand.

#### Erster eigener Lauf

Das Paket [`workflows/kurz`](../workflows/kurz/) zählt
die Zeilen in `notiz.txt` im Arbeitsordner. Es enthält diese Dateien.

```text
kurz/
  kurz.py
  kurz.toml
  templates/
    kurz/
      read.txt
```

Das Modul `kurz.py` zählt die Zeilen und liefert mit dem Ereignis `counted`
die Anzahl. `PLUG` stellt sie der Vorlage als Feld `lines` bereit.

```python
"""Paket kurz: eine eigene Operation zählt die Zeilen von notiz.txt."""

from ki_dev.ops.context.blocks import BLOCKS, FIELDS
from ki_dev.runner.turns import Plug


def count_lines(ctx):
    text = (ctx.workdir / "notiz.txt").read_text(encoding="utf-8")
    return {"event": "counted", "lines": len(text.splitlines())}


def _lines(turn):
    return turn.data["lines"]


PLUG = Plug({**FIELDS, "lines": _lines}, BLOCKS)
```

Der Ablauf `kurz.toml` startet die Operation. `read` nimmt ihr Ergebnis als
Eingabe und übergibt an `reader`.

```toml
name = "kurz"
ops = "./kurz"
start = "count"
final = ["finished"]

[roles.reader]
beads = "none"
worktree = "read"

[vocabulary]
kinds = ["machine", "work", "final"]
events = ["counted", "done"]
operations = ["count", "turn"]

[op.count]
do = "count_lines"
input = []
output = { lines = ["lines"] }
events = ["counted"]

[[state]]
id = "count"
kind = "machine"
operation = [{ do = "count" }]

[[state]]
id = "read"
kind = "work"
[[state.operation]]
do = "turn"
template = "read"
role = "reader"
input = { lines = "count" }

[[state]]
id = "finished"
kind = "final"

[[transition]]
source = "count"
event = "counted"
target = "read"

[[transition]]
source = "read"
event = "done"
target = "finished"
```

Die Vorlage `templates/kurz/read.txt` setzt die Vorgangs-ID und die
Zeilenzahl ein und zeigt die erwartete Antwort.

```text
Auftrag ${bead}

notiz.txt hat ${lines} Zeilen.

Antwort: {"event": "done"}
```

Starte im ki-dev-Klon mit `ki-dev`, `git` und `bd` im `PATH`. Lege einen
temporären Arbeitsordner mit Git-Ausgangsstand und `notiz.txt` an und
erstelle dort den Vorgang als Bead.

```sh
package_dir="$PWD/workflows/kurz"
run_dir="$(mktemp -d)"
git init -q -b main "$run_dir/work"
cd "$run_dir/work"
git config user.name Kurz
git config user.email kurz@example.invalid
printf '%s\n' eins zwei drei > notiz.txt
git add notiz.txt
git commit -qm 'Ausgangsstand'
bd init --quiet --prefix kurz --stealth --non-interactive
bead="$(bd create 'Zeilen zählen' \
  --description 'Zähle die Zeilen in notiz.txt.' \
  --design 'Lies die Datei im Arbeitsordner.' \
  --acceptance '1. Die Datei hat drei Zeilen.' --silent)"
```

Speichere das Profil neben dem Arbeitsordner. Die Pfade `.` beziehen
sich auf den Aufruf aus `work/`. Der Executor `mock` liefert die feste
Antwort `done`. Die Tabelle `[finalization]` ist ein Pflichtfeld des
Profils.

```sh
cat > ../mock.toml <<'EOF'
workdir = "."
access_profile = "read"

[reader]
executor = "mock"
answers = ['{"event":"done"}']

[finalization]
target_workdir = "."
target_ref = "refs/heads/main"
commit_message = "Ergebnis"
EOF
```

Starte in derselben Shell aus dem Arbeitsordner. `KI_DEV_FLOW_PATH`
verweist auf den Paketordner und `--profile` auf das Laufprofil.

```sh
KI_DEV_FLOW_PATH="$package_dir" ki-dev -f kurz start "$bead" \
  --profile ../mock.toml --runs-dir ../runs --run-id kurz
```

Die Ausgabe meldet `"status": "finished"` und `"state": "finished"`.
Die gespeicherte Übergabe an `reader` enthält `notiz.txt hat 3 Zeilen.`

```console
$ cat ../runs/kurz/handoffs/turns/*-reader.md
```

Fehlt `notiz.txt`, hält der Lauf bei `count` und meldet die fehlende Datei.

## Operation mit eigener Umgebung

Ops laufen im Interpreter von ki-dev: [`_import_local`](../src/ki_dev/flow/package.py)
lädt das Paket-Modul in den ki-dev-Prozess. Dort setzt eine Op nur die
Standardbibliothek und ki-dev mit seinen Abhängigkeiten voraus, etwa
Plumbum für Prozesse. Schwere Abhängigkeiten wie torch oder
scikit-learn gehören in ein `.venv` des Pakets. Die Op startet dessen
Interpreter als Unterprozess mit einer Argumentliste, ohne Shell. Ein-
und Ausgabe laufen als Dateien im Arbeitsordner, der Exitstatus ergibt
das Ereignis.

Das Paket [`workflows/umgebung`](../workflows/umgebung/) zeigt das
Muster. Die Op in `umgebung.py` ruft `tool.py` mit dem Interpreter aus
`.venv/bin/python` neben dem Modul auf. `tool.py` liest `input.txt` und
schreibt `output.txt` in den Arbeitsordner. Exit 0 ergibt `produced`,
jeder andere Exitstatus `failed`; der Ablauf `umgebung.toml` hat für
beide Ereignisse eine Kante. Fehlt der Interpreter oder überschreitet
das Werkzeug die Zeitgrenze, endet die Op mit einem Fehler statt mit
einem Ereignis.

```python
"""Paket umgebung: die Op startet tool.py im Paket-.venv."""

from pathlib import Path

from plumbum import local

PACKAGE = Path(__file__).parent
PYTHON = PACKAGE / ".venv" / "bin" / "python"


def run_tool(ctx):
    code, _, _ = local[str(PYTHON)].run(
        [str(PACKAGE / "tool.py"), "input.txt", "output.txt"],
        cwd=ctx.workdir, retcode=None, timeout=600,
    )
    return "produced" if code == 0 else "failed"
```

Das `.venv` richtet das Paket ein, ki-dev legt es nicht an. Im
Paketordner genügen `python -m venv .venv` und
`.venv/bin/pip install PAKETE`. Die `.gitignore` des Pakets schließt
`.venv/` aus.

## Prüfbefehl mit `checks.recheck`

Eine Paketfunktion führt Code des Agenten nie im ki-dev-Prozess aus.
Für eine erneute Prüfung bindet das Paket stattdessen die Katalogoperation
`checks.recheck` ein. Ein Paket mit eigenem Funktionsmodul lädt dafür
`pattern_catalog = ["ki_dev:review"]`. Das folgende Beispiel setzt ein
Paket voraus, das diesen Katalog bereits eingebunden hat. Es ergänzt
`recheck` in `[vocabulary].operations`, `ok` und `wrong` in
`[vocabulary].events` und `machine` in `[vocabulary].kinds`. Die
Bindung und ein aufrufender Zustand sind:

```toml
[op.recheck]
do = "checks.recheck"
input = []
output = { wrong = ["wrong"] }
events = ["ok", "wrong"]

[[state]]
id = "recheck"
kind = "machine"
operation = [{ do = "recheck" }]
```

Bei Exitstatus 0 liefert die Operation `ok` und eine leere Liste `wrong`.
Bei anderem Exitstatus liefert sie `wrong` mit höchstens 20 bereinigten
stdout-Zeilen; Startfehler, Zeitüberschreitung und Fehler beim Lesen der
Eingabe liefern ebenfalls `wrong` mit einer Diagnose. Der Ablauf braucht
für beide Ereignisse eine Kante.

Der Befehl steht im Laufprofil, zum Beispiel:

```toml
[recheck]
argv = ["python", "-"]
timeout_s = 60
stdin_file = "../pruefung.py"
```

`argv` ist eine nichtleere Liste nichtleerer Argumente. `timeout_s` ist
optional, muss positiv sein und beträgt standardmäßig 360 Sekunden.
`stdin_file` ist optional; ohne Datei ist stdin leer. Der Pfad muss relativ
zum Arbeitsordner sein und außerhalb davon liegen; die Datei muss lesbares
UTF-8 enthalten. Eine ungültige Tabelle ist ein Profilfehler. Nutzt der
Ablauf `checks.recheck` und fehlt `[recheck]`, hält `start` bei der
ersten Übergabe an; bei `resume` findet diese Übergabeprüfung nicht statt.
Erreicht der Lauf die Operation ohne vorherige Übergabe, liefert sie bei
fehlender Tabelle das Ereignis `wrong`.

Vor dem Umsetzer verborgen ist die Datei nur mit `[container]`: Die Prüfung
schützt den Arbeitsordner, das gemeinsame Git-Verzeichnis und die Ordner
in `[container].references`, auch bei Symlinks. Weitere Mounts des Launchers,
zum Beispiel `/beads`, kennt ki-dev nicht und schützt sie nicht.

## Parametrisierte Übergaben

Eine Übergabe an eine Sitzung (Agent oder Mensch als Bote) entsteht aus
ihrer Deklaration am Zustand oder an der Kante: Vorlage und
Kontextbausteine in ihrer Reihenfolge. So baut ki-dev einen wichtigen
Teil der Anfangsbedingungen einer Sitzung deterministisch aus vier
Parametern: Rolle aus dem Ablauf, Ort im Bead-Graph, Repo und
Ablaufzustand (etwa Rückmeldungen früherer Agenten). Das gilt für jeden
Executor, jedes Repo und jeden Ablauf gleich. Leitlinien sind ein
Sonderfall dieser parametrisierten Übergaben: Der Ablauf deklariert den
Baustein `guidelines`, das Repo seine Quellen in `.ki-dev/config.toml`.
Es gibt keinen Rückfall auf Leitlinien aus dem Paket.

```toml
[vocabulary]
context = ["epic_sections", "criteria", "attempt"]

[[state]]
id = "schreiben"
kind = "write"
operation = [{ do = "turn", template = "role-implement", context = [
  { use = "epic_sections" }, { use = "criteria" }, { use = "attempt" },
] }]
```

| Teil | Ort | Beispiel |
|---|---|---|
| Rendern | `runner/turns.py` (`render_turn`) | Vorlage füllen, Bausteine anhängen |
| Gemeinsame Bausteine | `ops/context/blocks.py` (`BLOCKS`) | `epic_sections` (Eltern-Epics), `criteria`, `source_refs`, `guidelines`, `checks` (Prüfbefehle des Laufs), `next_steps`, `attempt` |
| Gemeinsame Texte | `flow/templates/turns/` | `epic-intro`, `attempt-line` |
| Rollenvorlagen | `flow/templates/<satz>/` des Pakets | `review/role-implement.txt` |

Ein Paket steckt `Plug(FIELDS, {**BLOCKS, **eigene})` ein und nutzt davon,
was es deklariert. Der Plug steht als `PLUG` im Ops-Modul des Ablaufs
(`ops`); fehlt er dort oder hat der Ablauf kein Ops-Modul, gilt der Plug
des Gerüsts ([`handoff/turn.py`](../src/ki_dev/handoff/turn.py)).
`bind_turns` prüft beim Laden, dass jeder deklarierte Baustein und jeder
Platzhalter eingesteckt ist; sonst endet das Laden mit Ablauf- und
Bausteinnamen.

Felder und Bausteine erhalten die Eingabe `turn`
([`TurnInput`](../src/ki_dev/ops/context/turn_input.py)). `turn.data`
enthält die Laufdaten bei der Übergabe, etwa geprüfte Felder einer
früheren Turn-Antwort oder Felder, die eine Paket-Op über ihre Bindung
unter `output` ablegt. Im folgenden Beispiel gibt `collect_quotes` die
Zitate zurück
(`output = { quotes = ["quotes"] }`). Der Zustand danach deklariert
`context = [{ use = "quotes" }]` und `input = { quotes = "collect" }`.
Seine Vorlage nutzt den Platzhalter `${count}`:

```python
"""Paket citations: eine Op sammelt Zitate, ein Baustein zeigt sie."""

from ki_dev.ops.context.blocks import BLOCKS, FIELDS
from ki_dev.runner.turns import Plug


def collect_quotes(ctx):
    text = (ctx.workdir / "quotes.txt").read_text(encoding="utf-8")
    return {"event": "collected", "quotes": text.splitlines()}


def _count(turn):
    return len(turn.data["quotes"])


def _quotes(turn):
    quotes = turn.data["quotes"]
    return ["", "Zitate:", *(f"> {quote}" for quote in quotes)]


PLUG = Plug({**FIELDS, "count": _count}, {**BLOCKS, "quotes": _quotes})
```

Die Turn-Operation nimmt optional `session = "fresh"` an:

```toml
operation = [{ do = "turn", template = "role-implement", role = "worker", session = "fresh" }]
```

Dann beginnt jeder Aufruf dieses Zustands eine neue Sitzung der Rolle.
Wiederholungen und das Fortsetzen desselben Aufrufs (`resume`) nutzen
dessen Sitzung weiter. Ohne das Feld gilt eine Sitzung je Rolle und
Lauf. Jeder andere Wert ist ein Ladefehler (siehe
[Sitzungen je Rolle](ausfuehrer.de.md)).

## Eine Bindung

```toml
[op.finalize_history]
do = "git.finalize_history"
input = ["frozen_result"]
output = "final_result"
success = "history_finalized"
```

Der Ausführer liest `frozen_result`, ruft den Katalogeintrag
`git.finalize_history` auf, sichert das Artefakt, legt es unter
`final_result` ab und sendet `history_finalized`. Welche Kante dieses
Ereignis nimmt, wählt die Statechart-Bibliothek.

Mehrere Ergebnisfelder stehen als explizite Feldpfade da, keine
Ausdrücke:

```toml
output = { work_report = ["summary"] }
```

Liefert die Op selbst ein Ereignis (Review, Vorlauf), nennt die Bindung
statt `success` das erlaubte Vokabular:

```toml
[op.checks]
do = "checks.preflight"
input = []
output = {}
events = ["checks_passed", "checks_partial", "checks_failed"]
```

`success` und `events` schließen sich aus. JSON Schema prüft Bindungen,
Eingaben und Ergebnisse (`flow/binding.py`). Unbekannte Ops, ungenutzte
Bindungen und Ereignisse ohne Kante weist der Lader ab; ein Ereignis
außerhalb der Bindung weist der Ausführer ab. Austauschbar ist eine Op
nur mit demselben Datenvertrag: ein Patch ersetzt keinen Commit, wenn
die Folgeschritte einen Commit erwarten.

## Gemeinsame Muster

Jeder Review-Ablauf (`map`, `graph`, `materialize`, `investigate`,
`implement`) lädt seine Review-Topologie und die gemeinsamen Teile (Vokabular,
Befundklassen, `source`/`finished`) aus dem Katalog:

```toml
pattern_catalog = ["ki_dev:review"]

[[phase]]
id = "graph"
use = "write_review"
next = "finished"
```

`flow/patterns/review.toml` enthält `review_core` (Schreiben, Review,
Korrektur, Entscheidung) und die Variante `write_review` einmal;
`write_review_preflight` steht in `review_preflight.toml`,
`write_review_preflight_finalize` in `finalize.toml`. Eine Phase liefert nur Parameter
(nächste Phase, Akteure, Hinweise, Vorlagen). Ein Ablauf darf ein
gemeinsames Muster nicht überschreiben; eine Variante ist ein neues
Muster mit `extends`, kein Schalter.

## Paketabläufe mit Datenordner

Lege für jeden Datenlauf einen eigenen Arbeitsordner an. In diesem
Beispiel braucht das Paket die Datei `question.txt` und eine Audiodatei.
Git, `bd` und `ki-dev` müssen im `PATH` liegen. Der Befehl liest den
Git-Autor wie Git am Aufrufort und setzt ihn lokal im neuen Repo.
Wenn die Identität fehlt, setze `user.name` und `user.email` mit
`git config`.

```sh
ki-dev workdir init lauf4 --bead-title "Datenlauf 4" --prefix stimme \
  --copy /pfad/zu/question.txt --copy /pfad/zu/aufnahme.wav \
  --handoff-max-chars 12000
```

Der Zielordner muss fehlen oder leer sein. Ohne `--prefix` verwendet
`bd` den Ordnernamen als Präfix. Gib `--copy` für jede benötigte Datei
an. Die Dateien landen unter ihrem jeweiligen Dateinamen im Ziel und
bleiben uncommittet. Ist eine angegebene Datei nicht verfügbar, endet
die Initialisierung mit einem Fehler. `--handoff-max-chars` schreibt
`[tool.ki-dev.handoff].base_max_chars` in die `pyproject.toml` des
Arbeitsordners. Ohne die Option wird keine `pyproject.toml` angelegt.

Die Ausgabe nennt den Zielpfad und die ID des offenen Spiegelvorgangs
aus dem lokalen Beads-Speicher. Wechsle in den Arbeitsordner und
verwende diese ID beim Start des Pakets.

```sh
cd lauf4
ki-dev -f /pfad/zum/paket/stimme.toml start BEAD --profile /pfad/zu/profil.toml
```

## Ein Auftrag für viele Pakete mit `ki_dev:reihe`

Das [Beispielpaket `workflows/reihe`](../workflows/reihe/) bindet das
Muster `reihe` ein und liefert eigene Vorlagen für den Worker und die
Entscheidung des Menschen. Lege im Arbeitsordner eine Datei `auftrag.md`
mit dem gemeinsamen Auftrag und Eingaben wie `packages/a.json` an.
Starte den Ablauf mit einem Bead aus diesem Arbeitsordner.

```sh
ki-dev -f /pfad/zu/reihe/reihe.toml start BEAD --profile profil.toml
```

Die Paketauswahl sortiert die passenden Eingabepfade. Die Rolle
`worker` liest den Auftrag und jeweils eine Eingabedatei in einer
frischen Sitzung. Sie gibt das Ergebnis im Feld `answer` zurück, etwa
als `{"event":"submitted","answer":{"name":"Beispiel"}}`.

Die Paketbindung `[op.pruefen]` ruft eine Paketfunktion mit den
Eingaben `package` (relativer Paketpfad) und `answer` (Nutzlast) auf.
Die Funktion erhält ihre wirksamen Op-Parameter über `ctx.params`.
Sie gibt `passed` oder ein Objekt mit `event = "rejected"` und
einem nichtleeren Text in `meldung` zurück. Im Beispiel prüft die
Funktion, ob `answer.name` einen Text enthält.

Übernimm auch die Bindungen `[op.take]`, `[op.publish]`,
`[op.sample]`, `[op.discard]` und `[op.merge]` aus dem
[Beispielablauf](../workflows/reihe/reihe.toml). Das Ops-Modul bindet
die mitgelieferten Funktionen `take` und `sample` und den Kontext-Plug
`PLUG` ein. `publish`, `discard` und `merge` rufen die
Katalogoperationen `series.publish`, `series.discard` und
`series.merge` auf.
Die Projektion `usage_group = ["package"]` in `[op.take].output`
ordnet die Aufrufe im Laufprotokoll ihrem Eingabepfad zu.
Ergänze in bestehenden Bindungen der mitgelieferten Funktion `take`
den Startwert `inline_chars` in `params` und bei Bedarf beide Textfelder
in `output`.

Im Laufprofil setzt `[params.take]` den relativen Eingabe-Glob, die
Auftragsdatei, die Zahl der Prüfversuche und die Zeichengrenze je Datei.
`[params.sample]` setzt den Umfang `n` der Stichprobe. Hier stehen die
Startwerte des Beispiels.
Das Profil weist neben `worker` auch der Rolle `review` einen
Executor zu.

```toml
[params.take]
pakete = "packages/*.json"
auftrag = "auftrag.md"
versuche = 2
inline_chars = 20000

[params.sample]
n = 3

[limits]
max_steps = 1000
```

Bei einer Ablehnung enthält die nächste frische Sitzung die
Prüfmeldung. Nach dem letzten Versuch hält der Lauf mit Paketpfad
und Meldung. Setze ihn mit `resume LAUF --answer '{"event":"skip"}'`
zum nächsten Paket fort. Mit `{"event":"retry"}` beginnt die
Versuchszählung für dieses Paket erneut.

Der Ablauf veröffentlicht nur bestandene Antworten atomar unter
`results/accepted/<Eingabepfad>.json`. Eine vorhandene Ergebnisdatei
überspringt er bei der Paketauswahl. `results/summary.json` enthält
die Antworten und die übersprungenen Pakete mit ihren Meldungen.
`history LAUF` summiert die frischen Tokens aller Aufrufe je Paket.

Nach dem letzten Paket zieht `sample` zufällig `n` Paare aus Paket
und veröffentlichtem Ergebnis und legt sie unter `sample` in den
Laufdaten ab. Hat die Reihe weniger Ergebnisse als `n`, prüft die
Review alle; ohne Ergebnis führt der Lauf ohne Review zusammen. Die
Rolle `review` liest die Paare in einer frischen Sitzung, ohne Diff.
Sie antwortet mit `{"event":"PASS"}`, dann führt der Lauf zusammen.
Eine Ablehnung nennt je gezogenem Paket einen Grund, etwa
`{"event":"rejected","findings":[{"package":"packages/b.json","reason":"Name fehlt"}]}`.
Der Lauf hält dann mit den Paaren und Gründen. Mit
`{"event":"correct"}` verwirft er nur die genannten Ergebnisse, rechnet
diese Pakete in frischen Sitzungen neu und zieht danach eine neue
Stichprobe. Mit `{"event":"accept"}` führt er trotzdem zusammen und
vermerkt die Ablehnung unter `accepted_sample_rejection` in den
Laufdaten und in `results/summary.json`.
Für lange Reihen lassen sich `max_steps` und `max_agent_calls`
unter `[limits]` erhöhen.
Die Arbeit einer Reihe kann auch ein lokales Modell übernehmen
(Executor [`openai-http`](ausfuehrer-schutz.de.md#lokales-modell-openai-http)).
Setze für Executoren ohne Dateizugriff `${package_text}` und
`${assignment_text}` in die Arbeitsvorlage ein. `take` liest beide
Dateien als UTF-8 und die Beispielbindung übernimmt die Texte in die
Laufdaten. Überschreitet eine Datei `inline_chars`, endet `take` mit
einem Fehler, der den Dateipfad und die Grenze nennt. Für längere
Prompts setze `[tool.ki-dev.handoff].base_max_chars` in der
`pyproject.toml` des Arbeitsordners passend zur gesamten Basisübergabe
(Standard 5000 Zeichen).

## Ausführer

- Übergaben (`handoff/`): Jede Übergabe (`turn`, `ask`) geht über
  `runner/dispatch.py` an den Executor der Rolle. Daten von weiter
  vorn deklariert der Ablauf mit Herkunft (`input` an Operation oder
  Kante). Die Übergabeanbindung kennt weder Zustandsarten noch
  Ereignisse eines Musters: Deutung der Antworten, Katalog (`checks`
  über `[op.checks]`), Wächter und Eingaben der Übergaben liefern die
  Ops des Pakets (`ops` des Ablaufs, `package_ops(flow)`,
  Schnittstelle `handoff/package.py`). Für das Review-Muster nennt der
  Katalog sie einmal: `ops = "ki_dev.flow_ops.review"`. Pflichtfelder,
  Antworten und Laufbasis: [Antworten](antworten.de.md).
- `ki-dev -f implement` bindet über `ops = "ki_dev.runner.cli"` die
  Paketbefehle des gemeinsamen Ausführers. `flow/implement.toml`
  deklariert das Review-Muster mit Vorlauf und die Finalisierung aus
  `ki_dev:finalize`.
- `runner/package.py` ist der generische Ausführer ohne Fachwissen:
  Regionen aus `runner/run.toml`, `RunStore`, Abbruchfenster
  (`repeatable`, `uncertain`, `reconcile`). Ihn prüfen die Tests mit
  einem Testablauf (`tests/package_fixtures.py`).
