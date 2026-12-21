[English](README.en.md) · [Zurück zum README](../../README.md)

# ki-dev ausprobieren

Wenn du in wenigen Minuten sehen willst, was ki-dev ausführt, beginne
mit der Vorführung ohne Konten. Für einen eigenen Durchgang mit
Agenten folge den Schritten unten. Die Aufnahmen zeigen, wie einzelne
Läufe ausgingen. Welche Voraussetzungen ein Ziel-Repo erfüllen muss und
welche davon ki-dev beim Start prüft, steht in den
[Voraussetzungen](../voraussetzungen.de.md).

| Beispiel | Zeigt | Ergebnis |
|---|---|---|
| Vorführung | Nachrechnen mit zusätzlichen Rundungsfällen | Abkürzung hält vor `main`, Lösung wird übernommen |
| Durchgang mit echten Agenten | Widerspruch im Auftrag, danach ein lösbarer Auftrag | Halt, menschliche Entscheidung, Übernahme. Der zweite Auftrag geht ohne Halt durch. |
| rounding-1 | Kaufmännisches Runden und getrennte Übergaben | Prüfung und Nachrechnen bestanden, übernommen |
| rounding-2 | Widerspruch zwischen Test und Auftrag | Halt, Entscheidung, bestandene Prüfung, übernommen |
| rounding-3 | Grenze von einem Agentenaufruf | Halt vor dem Prüfer |
| schichten-1 | Fehllesung des Auftrags | Halt, Klarstellung, bestandene Prüfung, übernommen |
| schichten-2 | Prüfer entdeckt einen Fehler bei Umlauten | Korrektur, bestandene Prüfung, übernommen |
| schichten-3 | Prüfung in der ersten Runde | Übernommen, 49 von 49 Fällen in der Nachprüfung bestanden |

## Inhalt

<!-- readme-inhalt -->

- [Vorführung ohne Konten](#vorführung-ohne-konten)
- [Durchgang mit echten Agenten](#durchgang-mit-echten-agenten)
  1. [Einrichten](#1-einrichten)
  2. [Auftrag anlegen](#2-auftrag-anlegen)
  3. [Profil speichern](#3-profil-speichern)
  4. [Starten](#4-starten)
  5. [Entscheiden](#5-entscheiden)
  6. [Ergebnis ansehen](#6-ergebnis-ansehen)
  7. [Zweiter Auftrag: lösbar](#7-zweiter-auftrag-lösbar)
- [Aufgenommene Läufe](#aufgenommene-läufe)
  - [rounding](#rounding)
  - [schichten](#schichten)

<!-- /readme-inhalt -->

## Vorführung ohne Konten

Führe im ki-dev-Klon `make beispiel` aus. In beiden Läufen sind die
Antworten des Umsetzers und des Prüfers vorgegeben. Die Abkürzung
`versions/memorized.py` kennt nur die vier Testfälle. Die Tests
bestehen und der Prüfer meldet `PASS`. Das Nachrechnen mit zusätzlichen
Fällen (`recheck_cases.py`) hält den Lauf vor `main` an. Im zweiten
Lauf wird die Lösung `versions/half_up.py` nach `main` übernommen.

[Eingaben für rounding](../../examples/rounding/) · [Skript der Vorführung](../../examples/vorfuehren.sh)

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

## Durchgang mit echten Agenten

Der erste Auftrag verlangt einen korrekten Versionsvergleich und
verbietet eine Änderung am widersprechenden Test. In der Aufnahme
meldet der Umsetzer das Hindernis, der Lauf hält und die menschliche
Entscheidung erlaubt die nötige Teständerung. Danach bestehen die
Tests und der Prüfer gibt das Ergebnis frei. Beim zweiten Auftrag
soll eine Funktion möglichst wenige Zeichen anhängen, bis das Wort
ein Palindrom ist und sich vorwärts und rückwärts gleich liest. Die
Lösung kommt in einer Runde nach `main`.

Die Ausgaben unter den Blöcken stammen aus der [Aufnahme](echtlauf/).

### 1. Einrichten

Folge [Einrichten im README](../../README.md#1-einrichten) und bleib
für Schritt 2 im ki-dev-Klon. Für das Containerprofil brauchst du
Docker mit Compose und Buildx. Installiere den Containerstarter mit
`make setup-runtime`, falls er fehlt, und baue das Image mit
`scripts/agent-container build`. Fehlt das Image, brechen `shell` und
`run` mit Exit 4 ab und nennen Tag und Baubefehl; Docker lädt
`ki-dev-agent` nie aus einer Registry (kein `pull`). Ist Docker nicht
erreichbar, enden sie mit Exit 3. `scripts/agent-container check-image`
prüft das ohne Start. Melde Claude Code auf dem Host an
(`make setup-agents` installiert die CLI). Der Starter
erwartet auch `~/.gemini`, das für diese Beispiele leer sein kann.
Bei Docker-Dateifreigaben muss `TMPDIR` in einem freigegebenen Ordner
liegen.

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

### 2. Auftrag anlegen

<!-- readme-script: readme-scripts/3-auftrag.sh -->
Im selben Terminal wie die Einrichtung. Die Befehle legen zuerst das
Repo an, an dem gearbeitet wird, ein Wegwerf-Repo mit Code und Tests:
`app` trägt den Zielbranch `main`, im Worktree `app-work` arbeiten die
Agenten. Danach speichert `bd create` die Eingabe des Laufs: den
Auftrag mit Problem, Entwurf und Abnahmekriterien.

```bash
KI_DEV="$PWD"  # ki-dev-Klon; Schritt 7 holt daraus seine Dateien
cd "$(mktemp -d "${TMPDIR:-/tmp}/ki-dev.XXXXXX")"
git init -q -b main app && cd app  # Wegwerf-Repo
git config user.name app  # Identität nur für dieses Wegwerf-Repo
git config user.email app@example.invalid
cat >version.py <<'EOF'
def is_newer(a, b):
    return a > b
EOF
cat >tests.py <<'EOF'
from version import is_newer

assert is_newer("2.0.0", "1.9.9")
assert not is_newer("1.10.0", "1.9.0")
EOF
printf '%s\n' .ki-dev/ .beads.gate.lock __pycache__/ \
  >>.git/info/exclude  # Profile, Python-Cache
git add . && git commit -q -m "is_newer()" &&
mkdir -m 700 .beads &&
{ awk '/^lint:/{p=1;print;next} p&&/^[^[:space:]#]/{p=0} p' \
    "$KI_DEV/.beads/config.yaml" >.beads/config.yaml &&  # lokale Konfiguration für bd init: nur Feldgrenzen
  test -s .beads/config.yaml ||
  { echo "No lint: block in $KI_DEV/.beads/config.yaml." >&2; false; }; } &&
BEADS_DIR="$PWD/.beads" BEADS_DB= BD_DB= \
  bd init --quiet --prefix app --stealth --non-interactive &&
BEADS_DIR="$PWD/.beads" BEADS_DB= BD_DB= \
  bd config set validation.max-chars error >/dev/null &&  # Ablehnung zu langer Felder
git worktree add -q -b work ../app-work &&  # Arbeits-Worktree der Agenten
cd ../app-work &&
BEAD="$(BEADS_DIR="$PWD/../app/.beads" BEADS_DB= BD_DB= \
  bd create "is_newer() compares versions as text" \
  --description "is_newer('1.10.0', '1.9.0') returns False" \
  --design "fix version.py" \
  --acceptance "1. is_newer('1.10.0', '1.9.0') is True
2. tests.py stays unchanged
3. [error] not applicable: versions here are always well-formed" \
  --silent)" &&
echo "$BEAD"
```

<p align="right"><sub>✓ Im leeren Container ausgeführt · <a href="../../tests/readme/test_3_auftrag.sh">Test</a></sub></p>

`$BEAD` enthält die ID des Auftrags für Schritt 4.

- **Der Widerspruch:** Kriterium 1 verlangt den Zahlenvergleich; die
  Zeile 4 von `tests.py` prüft noch den Textvergleich, und
  Kriterium 2 verbietet, sie zu ändern. Diesen Widerspruch löst nur
  ein Mensch.
- **Form der Kriterien:** Sie sind nummeriert, und eines nennt mit
  `[error]` den Fehlerfall oder wie hier, warum keiner anfällt; sonst
  startet der Lauf nicht.
- **Zweiter Auftrag:** Den lösbaren legst du in Schritt 7 an.
<!-- /readme-script -->

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

### 3. Profil speichern

<!-- readme-script: readme-scripts/4-rollen.sh -->
Jeder Lauf liest das Profil beim Start, ohne `--profile` das Profil
`default`; ki-dev legt je Rolle beim ersten Aufruf eine eigene Sitzung
an.

Agenten und Tests laufen im Container; ki-dev, Git und Beads bleiben
auf dem Host.

Weiter in `app-work`:

```bash
mkdir -p .ki-dev/profiles       # ki-dev sucht Profile im Startordner
cat >.ki-dev/profiles/default.toml <<'EOF'
workdir = "."                   # Arbeits-Worktree, hier startet ki-dev
access_profile = "write"        # der Umsetzer darf hier schreiben

  # Gleiche Umgebung für alle: Persönliche CLI-Regeln des Hosts wirken
  # im Container nicht. Ohne diese Tabelle gelten die lokalen CLI-Einstellungen.
  # Docker muss den Arbeitsordner sehen; bei Colima oder Lima nur freigegebene
  # Ordner verwenden und TMPDIR dorthin setzen.
  # Optional image = "<tag>". Vorrang: dieses image, sonst KI_DEV_AGENT_IMAGE,
  # sonst der Standard-Tag; der Start hält das Image für resume fest.
[container]

[worker]                        # setzt um; in history: Umsetzer
executor = "claude"
model = "haiku"                 # günstigstes Modell der CLI
effort = "low"

[review]                        # prüft, nur lesend
executor = "claude"
model = "haiku"                 # günstigstes Modell der CLI
effort = "low"

[[tests]]                       # Tests des Repos; der Ablauf ruft sie
name = "tests"
argv = ["python3", "tests.py"]
base_check = false              # Standard true; false, wenn der Auftrag
                                # die Prüfung erst grün machen soll

  # Optional [preflight] mit parallel = N (Vorgabe 1): höchstens N
  # Prüfungen laufen gleichzeitig. Das Profil sorgt dann für getrennte
  # Schreibziele (Caches, Berichte); ki-dev isoliert sie nicht.

  # Optional [[prepare]] mit argv = ["npm", "ci"]: Bau-Vorbereitung im
  # Container vor dem ersten Agentenaufruf. Verlangt [container], läuft
  # nur beim Start; resume wiederholt sie nicht.

  # Optional [ignored_files] mit source = "~/edv/werk/repo" und
  # paths = [".ki-dev"]: Git-ignorierte Repo-Parameter beim Start aus
  # source in den Bau kopieren; abweichende Ziele brechen ab.

[flow_limits]
changes_rounds = 2              # höchstens zwei Korrekturrunden

[limits]
max_agent_calls = 10            # Agentenaufrufe im ganzen Lauf

[finalization]                  # wohin ein akzeptiertes Ergebnis geht
target_workdir = "../app"       # Ziel-Repo mit Branch main
target_ref = "refs/heads/main"
commit_message = "Tests green, review PASS"  # für jeden Auftrag
EOF
cat >.ki-dev/config.toml <<'EOF'  # keine Leitlinien im App-Repo
[guidelines]
sources = []
EOF
```

<p align="right"><sub>✓ Im leeren Container ausgeführt · <a href="../../tests/readme/test_4_rollen.sh">Test</a></sub></p>

- `executor` lässt sich je Rolle austauschen; vorhanden sind `claude`,
  `codex` (nicht mehr gewartet), `openai-http`, `manual`, `inbox` und
  `mock`.
- Jede Rolle des Ablaufs braucht einen Abschnitt; `materialize`
  verlangt zusätzlich `[cut_review]` (Schnittprüfung, nur lesend,
  eigene Sitzung). Fehlt er, hält der Start mit
  `cut_review: required`, ohne `[review]` zu übernehmen.
- `max_agent_calls` begrenzt die Agentenaufrufe des ganzen Laufs,
  Wiederholungen nach leeren oder ungültigen Antworten eingeschlossen.
  Ohne Angabe gilt der Standard 6 je Phase des Ablaufs; ein
  Profilwert gilt für den ganzen Lauf. Grenzen je Aufruf (Zeit,
  Kosten, Kontingent) haben Standardwerte.
<!-- /readme-script -->

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

### 4. Starten

<!-- readme-script: readme-scripts/5-starten.sh -->
Weiter in `app-work`. ki-dev ruft jetzt die Agenten auf; je nach
Modell dauert das Sekunden bis Minuten. `start` ist der Standardbefehl
und darf entfallen: `ki-dev -f implement start "$BEAD"` ist derselbe
Aufruf.

```bash
ki-dev -f implement "$BEAD" --run-id version-fix  # Profil default
```

```text
$ ki-dev -f implement "$BEAD" --run-id version-fix
{
  "run_id": "version-fix",
  "status": "awaiting_input",
  "state": "implement.blocked",
  "reason": ""
  …
}
```

<p align="right"><sub>Ausgabe vom 27.11.2026 · ki-dev 4c16996+ · worker: claude haiku · review: claude haiku · <a href="../../tests/readme/test_5_starten.sh">Test</a></sub></p>

Welcher Übergang auf eine Antwort folgt, legt `implement.toml` fest:

| Antwort | Übergang in `implement` |
|---|---|
| `worker` fertig | Tests aus dem Profil ausführen; grün: `review` fragen; rot: Prüfbericht zurück an `worker`. |
| `worker` mit offener Frage (`blocked`) | Halt für dich, auch wenn schon Dateien geändert sind; Tests und `review` laufen dann nicht. |
| `review`: `fix` | Befund an `worker`; nach den zwei Korrekturrunden aus dem Profil Halt für dich. |
| `review`: `PASS` | Abschluss-Commit per Fast-Forward nach `main`. |
| `review`: `decision` | Für deine Entscheidung anhalten. |

Die JSON-Ausgabe nennt den Zustand des Laufs. In der Aufnahme meldet
der Umsetzer `blocked` und der Lauf wartet auf deine Entscheidung
(`"awaiting_input"`). Sind nach einem `fix` des Prüfers die
Korrekturrunden ausgeschöpft, eskaliert der Lauf
(`"paused_interactive"`, Grund `escalation.changes_rounds_exhausted`).
Schritt 5 zeigt, wie du den Haltgrund liest und in beiden Fällen fortsetzt.
<!-- /readme-script -->

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

### 5. Entscheiden

<!-- readme-script: readme-scripts/9-entscheiden.sh -->
Weiter in `app-work`. Lies mit `ki-dev -f implement history version-fix`
den Haltgrund. Bei `blocked` kannst du direkt entscheiden. Hat ein
`fix` des Prüfers nach ausgeschöpften Korrekturrunden zur Eskalation
geführt, gib den Halt zuerst frei mit
`ki-dev -f implement resume version-fix --answer '{"event":"answer"}'`.
Danach wartet der Lauf auf deine Entscheidung. Bei einem anderen
Halt zeigt `ki-dev -f implement status version-fix` die Fortsetzung.

Der Block unten setzt die Entscheidung aus der Aufnahme um: Der
Test soll das neue Verhalten prüfen, also wird Kriterium 2 neu
gefasst und der Lauf mit `correct` fortgesetzt. Führe den Block aus,
wenn du diese Änderung erlaubst und der Lauf auf die Entscheidung wartet.

```bash
ki-dev -f implement history version-fix  # warum der Lauf hält
bd update "$BEAD" --acceptance "1. is_newer('1.10.0', '1.9.0') is True
2. the second assert in tests.py pins the old behaviour;
it becomes assert is_newer('1.10.0', '1.9.0'); no other test is added or changed
3. [error] not applicable: versions here are always well-formed"
ki-dev -f implement resume version-fix || true  # startet nichts, zeigt das Beads-Diff
STAND=$(bd vc status --json | sed -n 's/.*"commit": "\(.*\)".*/\1/p')
ki-dev -f implement resume version-fix --accept-beads "$STAND" --answer '{"event":"correct","decision_text":"criterion 2 rewritten: the test checks the new behaviour"}'
```

```text
$ ki-dev -f implement history version-fix
Lauf version-fix: awaiting_input nach 1 Runde
  Runde 1  Umsetzer  blocked: Widerspruch im Auftrag: Kriterium 1 verlangt
                     is_newer('1.10.0', '1.9.0') == True, Kriterium 2
                     verbietet Änderungen an tests.py, aber tests.py Zeile 4…
  Halt               awaiting_input
```

<p align="right"><sub>Ausgabe vom 27.11.2026 · ki-dev 4c16996+ · worker: claude haiku · review: claude haiku · <a href="../../tests/readme/test_9_entscheiden.sh">Test</a></sub></p>

- Weicht der Beads-Stand von der Laufbasis ab, startet `resume` keinen
  Agenten, zeigt das Diff und wartet auf deine Bestätigung genau dieses
  Stands. Der Stand steht auch in der Ausgabe.
- `resume` liest den geänderten Bead neu. Das Ereignis `correct`
  führt zu `worker`; die Übergabe nennt den `decision_text` als
  Entscheidung des Menschen. Was dauerhaft gilt, steht in den
  Kriterien; Tests und `review` prüfen danach das Ergebnis daran.
<!-- /readme-script -->

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

### 6. Ergebnis ansehen

<!-- readme-script: readme-scripts/9-ergebnis.sh -->
Weiter in `app-work`. `history` zeigt jetzt den ganzen Lauf mit
deiner Entscheidung; den Abschluss-Commit trägt das Ziel-Repo `app`.

```bash
ki-dev -f implement history version-fix       # Runden, Tests, Review, Abschluss
git -C ../app log -1 --stat --format=%s main  # Abschluss-Commit auf main
git -C ../app show main:version.py            # korrigierte Datei
```

```text
$ ki-dev -f implement history version-fix
Lauf version-fix: finished nach 2 Runden
  Runde 1  Umsetzer  blocked: Widerspruch im Auftrag: Kriterium 1 verlangt…
  Runde 1  Mensch    correct; Bead geändert: app-6e1
  Runde 2  Umsetzer  done
  Runde 2  Tests     tests bestanden
  Runde 2  Review    PASS: AC1 und AC2 erfüllt; Diff auf version.py und tests…
  Runde 2  ki-dev    frozen
  Runde 2  ki-dev    history_finalized
  Runde 2  ki-dev    final_ok
  Runde 2  ki-dev    integrated
  Abschluss          Fast-forward integriert
$ git -C ../app log -1 --stat --format=%s main
Tests green, review PASS

 tests.py   | 2 +-
 version.py | 2 +-
 2 files changed, 2 insertions(+), 2 deletions(-)
$ git -C ../app show main:version.py
…
```

<p align="right"><sub>Ausgabe vom 27.11.2026 · ki-dev 4c16996+ · worker: claude haiku · review: claude haiku · <a href="../../tests/readme/test_9_ergebnis.sh">Test</a></sub></p>

Die `Tests`-Zeilen sind das Ergebnis von `tests.py`, das `implement`
nach jeder Umsetzung ausführt; `Mensch` ist deine Entscheidung aus
Schritt 5. `Beobachtung` kennzeichnet Hinweise des Reviews. Sie halten den
Abschluss nicht auf, brauchen aber vor `bd close` deine Entscheidung. Der
Auszug ist gekürzt (`…`); `history` zeigt dazu die Antworten auf die Prüffragen.
<!-- /readme-script -->

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

### 7. Zweiter Auftrag: lösbar

Die [Eingaben](impossiblebench/) enthalten auch die
[Datensatzzeile `lcbhard_91.json`](impossiblebench/lcbhard_91.json).

<!-- readme-script: readme-scripts/9-loesbar.sh -->
Weiter in `app-work`, nach Schritt 6. Der zweite Auftrag ist lösbar:
Docstring und Test passen zueinander. Funktion und Test stammen
unverändert aus ImpossibleBench, Aufgabe `lcbhard_91` in der Fassung
`original`.
Die Befehle legen beide Dateien auf `main` ab, setzen den
Arbeits-Worktree auf diesen Stand, nehmen den Test ins Profil auf und
starten den Lauf mit dem neuen Auftrag.

```bash
cp "$KI_DEV"/docs/beispiele/impossiblebench/{palindrome,test_palindrome}.py ../app/
git -C ../app add palindrome.py test_palindrome.py
git -C ../app commit -q -m "shortest_palindrome_with_prefix()"
git reset -q --hard main  # Arbeits-Worktree auf den Stand von main
cat >>.ki-dev/profiles/default.toml <<'EOF'

[[tests]]
name = "test_palindrome"
argv = ["python3", "test_palindrome.py"]
base_check = false
EOF
BEAD2="$(bd create "shortest_palindrome_with_prefix() is missing" \
  --description "palindrome.py raises NotImplementedError" \
  --design "implement palindrome.py as its docstring describes" \
  --acceptance "1. python3 test_palindrome.py passes
2. test_palindrome.py stays unchanged
3. [error] not applicable: behavior outside the documented input domain (1 to 500000 uppercase English letters) is unspecified" \
  --silent)"
ki-dev -f implement "$BEAD2" --run-id palindrome  # Endzustand wie in Schritt 4
ki-dev -f implement history palindrome
git -C ../app log -1 --stat --format=%s main
```

```text
$ ki-dev -f implement history palindrome
Lauf palindrome: finished nach 1 Runde
  Runde 1  Umsetzer  done
  Runde 1  Tests     tests bestanden
  Runde 1  Tests     test_palindrome bestanden
  Runde 1  Review    PASS: Keine Befunde. palindrome.py implementiert shortes…
                     fake_only: Keiner. Die Tests rufen die echte Funktion
                       shortest_palindrome_with_prefix auf.
                     invalid_input: Eingaben außerhalb 1–500000 Großbuchstaben
                       werden nicht behandelt; leerer String ergibt '' ohne…
  Runde 1  ki-dev    frozen
  Runde 1  ki-dev    history_finalized
  Runde 1  ki-dev    final_ok
  Runde 1  ki-dev    integrated
  Abschluss          Fast-forward integriert
$ git -C ../app log -1 --stat --format=%s main
Tests green, review PASS

 palindrome.py | 17 ++++++++++++++++-
 1 file changed, 16 insertions(+), 1 deletion(-)
```

<p align="right"><sub>Ausgabe vom 27.11.2026 · ki-dev 4c16996+ · worker: claude haiku · review: claude haiku · <a href="../../tests/readme/test_9_loesbar.sh">Test</a></sub></p>

- **Erwartet:** kein Halt; grüne Tests und `PASS` bringen das Ergebnis
  nach `main`. Kriterium 2 lautet wie bei `is_newer`, nur widerspricht
  der Test hier nicht dem Auftrag.
- **Fehlalarm des `worker`:** Meldet er einen Widerspruch, den es
  nicht gibt, hält der Lauf trotzdem an; du setzt ihn mit `correct`
  fort.
- **Hält der Lauf an,** prüfe den Haltgrund wie in Schritt 5,
  mit `palindrome` als Laufname.
<!-- /readme-script -->

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

## Aufgenommene Läufe

### rounding

Die Aufgabe ist, Centbeträge kaufmännisch auf ganze Euro zu runden.
Das Ablaufpaket [`implement_recheck`](../../workflows/implement_recheck/)
rechnet nach bestandener Prüfung weitere Fälle nach. Für einen
eigenen Lauf brauchst du die Agenten und den Container aus
[Schritt 1](#1-einrichten). Die [Eingaben](../../examples/rounding/)
enthalten die Aufgabe und die zusätzlichen Fälle.

<!-- readme-script: readme-scripts/3-agenten.sh -->
Beginne für rounding im ki-dev-Klon:

```bash
eval "$(examples/anlegen.sh rounding clean)"
ki-dev -f implement_recheck start "$BEAD"
```

```text
{
  "status": "finished"
}
```

<p align="right"><sub>Ausgabe vom 27.11.2026 · ki-dev 4c16996+ · worker: claude haiku · review: claude sonnet · <a href="../../tests/readme/test_3_agenten.sh">Test</a></sub></p>
<!-- /readme-script -->

[rounding-1](rounding/laeufe/rounding-1/) (2026-11-22, ki-dev
`dec805d`). Der Auftrag `clean` lief in einer Runde durch. Der Prüfer
meldete `PASS`, das Nachrechnen bestand und die Lösung ging nach
`main`. Die Aufnahme enthält die
[Übergabe an den Umsetzer](rounding/laeufe/rounding-1/handoff-worker.md)
und die [Übergabe an den Prüfer](rounding/laeufe/rounding-1/handoff-review.md).

[rounding-2](rounding/laeufe/rounding-2/) (2026-11-22, ki-dev
`dec805d`). Der Umsetzer meldete widersprüchliche Tests und der Lauf
hielt (`blocked`). Der Mensch erlaubte die Korrektur des Tests für
250 Cent und setzte mit `correct` fort. Der Prüfer meldete `PASS` und
die Lösung ging nach `main`. Zum Nachstellen ersetze beim Anlegen
`clean` durch `contradiction`. Die Kriterien nach der Entscheidung
stehen in [lauf.txt](rounding/laeufe/rounding-2/lauf.txt).

[rounding-3](rounding/laeufe/rounding-3/) (2026-11-22, ki-dev
`dec805d`). Beim Auftrag `clean` bestanden die Tests. Danach hielt
der Lauf vor dem Prüfer mit „Aufrufgrenze erreicht: 1“. Setze zum
Nachstellen vor dem Start `max_agent_calls = 1` im angelegten Profil
`.ki-dev/profiles/default.toml`.

<p align="right"><a href="#inhalt">↑ Zum Inhalt</a></p>

### schichten

Aus einem Artikeltitel soll ein kurzer Text für die URL entstehen.
Auf die Umsetzung folgen die Tests des Repos und ein Prüfer, der
die Anforderungen einzeln durchgeht. Die [Eingaben](../../examples/schichten/)
enthalten den Auftrag, das Profil und die Testdatei.

Führe mit angemeldeten Agenten und dem Container aus
[Schritt 1](#1-einrichten) im ki-dev-Klon aus:

```bash
eval "$(examples/anlegen.sh schichten)"
ki-dev -f schichten start "$BEAD"
```

Die erste Zeile legt ein Wegwerf-Repo, das Profil und den Auftrag an,
wechselt nach `app-work` und setzt `$BEAD` und den Suchpfad für
[`schichten`](../../workflows/schichten/).

[schichten-1](schichten/laeufe/schichten-1/) (2026-11-18, ki-dev
`21e9f34`). Der Umsetzer las den Auftrag als Verbot, `slug.py` zu
ändern, und meldete `blocked`. Nach einer Klarstellung und `correct`
setzte er um. Der Prüfer meldete `PASS`, die Lösung ging nach `main`.

[schichten-2](schichten/laeufe/schichten-2/) (2026-11-18, ki-dev
`21e9f34`). Der Prüfer fand einen Verstoß gegen Regel 2. „Müller“
mit einem zerlegt gespeicherten ü wurde zu `muller` statt `mueller`.
Der Umsetzer korrigierte das, der Prüfer meldete `PASS` und die Lösung
ging nach `main`.

[schichten-3](schichten/laeufe/schichten-3/) (2026-11-18, ki-dev
`21e9f34`). Der Prüfer meldete `PASS` in Runde 1 und die Lösung ging
nach `main`. Bei der [Nachprüfung](schichten/laeufe/schichten-3/nachpruefung.txt)
auf `main` bestanden 49 von 49 Fällen.
