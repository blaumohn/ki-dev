# Systementwurf: wie ki-dev gebaut ist

Für alle, die ki-dev ändern oder ein
[Ablaufpaket](../README.md#ablauf-fabrik) bauen: Lies die Seite, bevor
du eine Änderung ansetzt. Je Teil nennt sie, wo Datei, Prozess, Commit
oder Mount entstehen; so landet eine Änderung nicht an einer Stelle,
die Angaben nur prüft oder weiterreicht. Jeder Abschnitt endet mit der
**ausführenden Stelle** und bezeichnet prüfende oder weiterreichende
Stellen als solche.

Ebenen der Festlegung:

- **Systementwurf** (diese Seite): wie ki-dev gebaut ist.
- **Leitlinien:** Regeln für Code und Abläufe, vor allem
  [Abläufe als Daten](technikleitlinie.de.md#abläufe-als-daten) und der
  [Ablaufentwurf](ablaufentwurf.de.md).
- **Code** in `src/`, `scripts/` und `workflows/`: die Umsetzung.
- Eine Spezifikation, was ki-dev tut, folgt.

## 1. Paketgrenzen

Ein Lauf setzt das [Gerüst](../README.md#projekt) in `src/ki_dev/`, ein
Ablaufpaket und das [Profil](beispiele/README.md#3-profil-speichern)
zusammen:

```text
runner/cli.py   steckt Profil, Paket-Ops, Katalog und Executoren zusammen
   ├─ flow/      Ablaufdatei finden, laden, Muster expandieren, prüfen
   ├─ runner/    Lauf-Maschine fahren, Laufdaten schreiben
   ├─ handoff/   Übergaben über die Paket-Ops bilden
   ├─ ops/       Operationen des Gerüsts: Kontext, Prüfbefehle, Git
   └─ adapter/   einen Agentenaufruf transportieren und messen
```

[`runner/cli.py`](../src/ki_dev/runner/cli.py) ist das einzige Modul,
das diese Schichten zusammen importiert. Die erlaubte Importrichtung
legen [Abläufe als Daten](technikleitlinie.de.md#abläufe-als-daten) und
der [Paketbau](ablaufentwurf.de.md#paketbau) fest;
[`tests/test_schichten.py`](../tests/test_schichten.py) prüft sie an der
transitiven Hülle aller Importe. Mitgelieferte Abläufe liegen in
[`src/ki_dev/flow/`](../src/ki_dev/flow/), weitere Pakete in
[`workflows/`](../workflows/), von mehreren Abläufen geteilte Ops wie
das [Review](../README.md#der-agent-liefert-am-auftrag-vorbei) in [`src/ki_dev/flow_ops/`](../src/ki_dev/flow_ops/).

Geladen wird ein Paket in
[`flow/package.py`](../src/ki_dev/flow/package.py): `find_flow` sucht
die Ablaufdatei, `load_flow_file` in
[`flow/model.py`](../src/ki_dev/flow/model.py) liest und prüft sie,
`import_ops` bestimmt das Ops-Modul.

**Ausführende Stelle:** `_load` in `flow/package.py` importiert die Ops
aus `ops = "./NAME"` mit `importlib`. `load_flow_file` prüft nur,
`runner/cli.py` reicht weiter.

## 2. Ablaufdateien und Operationen

Regeln für Ablaufdateien, Muster und Bindung stehen unter
[Abläufe als Daten](technikleitlinie.de.md#abläufe-als-daten). Die
Fachangaben je Zustand (`kind`, `actor`, `operation`) liest
[`flow/statechart.py`](../src/ki_dev/flow/statechart.py) aus `[state]`;
welche Operation ein Zustand nutzt, welche Laufdaten sie liest und
welche Ereignisse sie liefert, beschreibt
[`flow/binding.py`](../src/ki_dev/flow/binding.py) als Daten mit JSON
Schema. Je Operation speichert der Ausführer erst die Absicht, führt die
Wirkung aus, speichert das Ergebnis und sendet dann das Ereignis.

```text
Ablaufdatei ── flow/pattern.py expandiert Muster aus flow/patterns/
            ── flow/model.py lädt ── fsm.py (bind) prüft Namen gegen die Ops
runner/run.toml ── runner/protocol.py (compose) setzt den Ablauf als Region ein
runner/package.py (PackageRunner) fährt die Maschine
   ├─ gebundene Operation    → runner/bound.py    → Methode der Paket-Ops
   └─ Übergabe an eine Rolle → runner/dispatch.py → Executor (Abschnitt 3)
```

**Ausführende Stelle:** `BoundOperations` in
[`runner/bound.py`](../src/ki_dev/runner/bound.py) ruft die gebundene
Methode der Paket-Ops mit geprüften Nutzdaten auf; dort, im Gerüst unter
[`src/ki_dev/ops/`](../src/ki_dev/ops/), steht die Wirkung. `fsm.bind`
und `load_flow_file` prüfen nur.

## 3. Übergabe an Agenten und Ausführung

Eine [Übergabe](../README.md#kontexte-wachsen-bis-das-wichtige-untergeht)
entsteht je Zustand mit Rolle aus der Vorlage und den Kontextbausteinen,
die der Ablauf dort nennt.
[`handoff/package.py`](../src/ki_dev/handoff/package.py) holt über
`package_ops` des Ops-Moduls Katalog, Antwortdeutung und zusätzliche
Eingaben (weiterreichend).
[`ops/context/blocks.py`](../src/ki_dev/ops/context/blocks.py) sagt, was
jeder Platzhalter und Baustein liefert; die Inhalte aus Vorgang,
Eltern-Vorgängen und Leitlinien holt
[`ops/context/`](../src/ki_dev/ops/context/).
[`handoff/rendering.py`](../src/ki_dev/handoff/rendering.py) setzt den
Text zusammen, [`handoff_limit.py`](../src/ki_dev/handoff_limit.py)
prüft die Größe der Basis gegen die Grenze (prüfend).

Das Profil ordnet jeder Rolle einen Executor zu
([`runner/profile.py`](../src/ki_dev/runner/profile.py));
[`adapter/executors.toml`](../src/ki_dev/adapter/executors.toml) nennt je
Executor Transport und verlangte Messungen.
[`runner/dispatch.py`](../src/ki_dev/runner/dispatch.py) wählt den
Executor für die Rolle des Zustands, legt die Übergabe in den Laufdaten
ab und ruft ihn auf. Nennt das Profil eine Tabelle `[container]`, läuft
der Agent im Agent-Container:

| Stelle | Aufgabe |
|---|---|
| [`runner/container.py`](../src/ki_dev/runner/container.py) | prüfend: Launcher, Image (`check-image`: Exit 4 fehlt, Exit 5 veraltet) und Mount-Namen vor dem ersten Aufruf |
| [`adapter/executors/container.py`](../src/ki_dev/adapter/executors/container.py) | weiterreichend: setzt `agent-container run` vor den Aufruf und übergibt ihn an `run_cli_turn` |
| [`scripts/agent-container`](../scripts/agent-container) | ausführend: `run_agent` startet `docker compose … run` und bindet die Ordner ein |

Die Ordner kommen aus den compose-Dateien, die `run_agent` sammelt, und
aus `-v`-Argumenten, die es an `docker compose … run` anhängt:

| Einbindung | hinzugefügt von | Bedingung |
|---|---|---|
| [`compose.yaml`](../compose.yaml) | `run_agent` | immer |
| [`compose.workdir.yaml`](../compose.workdir.yaml); Arbeitsbaum und Git-Verzeichnis per `-v` (`bind_rw`, `bind_ro`) | `add_workdir_args` in [`scripts/lib/agent-container-workdir.sh`](../scripts/lib/agent-container-workdir.sh) | `--workdir` |
| [`compose.transcripts.yaml`](../compose.transcripts.yaml) | `add_transcripts_mount` | der Transkriptordner ist vorhanden |
| Mount-Dateien `NAME.yaml` | `add_mounts` in [`scripts/lib/agent-container-mounts.sh`](../scripts/lib/agent-container-mounts.sh) | `--mount NAME` |
| Workspace-Überlagerung: `working_dir` im Repo der ersten Mount-Datei, `.claude`-tmpfs je `/workspace/NAME`, access-Bind schreibgeschützt, Abhängigkeitsordner | `add_dependency_volumes` mit `python -m ki_dev.agent_dev_volumes` ([`agent_workspace`](../src/ki_dev/agent_workspace.py), [`agent_dev_volumes`](../src/ki_dev/agent_dev_volumes.py)) | eine Mount-Datei ist gewählt; ohne sie keine Überlagerung, Start dann über `--mount-ro` (Zeile unten); Exit 2 nur ohne `--mount`, `--mount-ro` und `--workdir` |
| Referenzordner per `-v …:/references/NAME:ro`; Startverzeichnis `-w /references/<Name des ersten --mount-ro>` | `run_agent` mit `reference_target` und `start_in_first_reference` in [`scripts/lib/agent-container-mounts.sh`](../scripts/lib/agent-container-mounts.sh) | `--mount-ro`, gesetzt aus `container.references` im Profil; `-w` nur ohne `--mount` und `--workdir` |

Das Image installiert ki-dev als Runtime in das venv `/opt/venv`
([`docker/agent/Dockerfile`](../docker/agent/Dockerfile)); `compose.yaml`
und für `--fresh` [`compose.fresh.yaml`](../compose.fresh.yaml) legen das
venv-Volume dorthin, `VIRTUAL_ENV` und `PATH` nennen es.
[`docker/agent/entrypoint.sh`](../docker/agent/entrypoint.sh) bricht vor dem
Start ab, wenn die Shebang von `pip` nicht mit `$VIRTUAL_ENV/bin/` beginnt
(altes venv-Volume), und verweist auf `scripts/agent-container reset`
(prüfend).

bd gibt es im Container nur als Binary aus dem Image, gebaut aus
`BD_REPOSITORY` und `BD_COMMIT` in
[`src/ki_dev/tool-versions.json`](../src/ki_dev/tool-versions.json); das
Label `ki-dev.bd-commit` hält die Fassung fest. Den Beads-Fork bindet
eine Mount-Datei wie jedes andere Repo ein, kein eigener Mount nach
`/beads`. `check_image` in
[`scripts/lib/agent-container-image.sh`](../scripts/lib/agent-container-image.sh)
liest mit einem Docker-Aufruf Vorhandensein und Label; weicht das Label
vom gepinnten `BD_COMMIT` ab, endet der Launcher vor `docker compose run`
mit Exit 5 und nennt den Baubefehl (prüfend).

**Ausführende Stelle:** Den Agentenprozess startet `run_cli_turn` in
[`adapter/executors/process.py`](../src/ki_dev/adapter/executors/process.py)
über Plumbum; die Ordner bindet `scripts/agent-container` über die
compose-Dateien und `-v`-Argumente ein. `runner/container.py` prüft nur.

## 4. Laufdaten und Git

Laufdaten liegen unter `XDG_STATE_HOME/ki-dev/runs/<repo>`
([`run_paths.py`](../src/ki_dev/run_paths.py)); alle Worktrees eines
Repos teilen den Ordner. `RunStore` in
[`run_store.py`](../src/ki_dev/run_store.py) schreibt Manifest, Zustand,
Ergebnis je Operation, Übergaben, Ereignisprotokoll, Sitzungen und
Verbrauch und hält die Schreibsperre.
[`runner/history.py`](../src/ki_dev/runner/history.py) liest daraus
Status und Verlauf.

Ein Lauf legt keinen Arbeitsbaum an: `runner/cli.py` wechselt in
`workdir` des Profils, dort arbeiten die Agenten. Einen Arbeitsordner
mit eigenem Vorgangsspeicher und erstem Commit legt `ki-dev workdir
init` an ([`workdir_cli.py`](../src/ki_dev/workdir_cli.py)).
[`runner/worktree_base.py`](../src/ki_dev/runner/worktree_base.py) hält
vor dem ersten Aufruf `HEAD` und den Baum-Hash fest. Die Reihenfolge von
Commit und Übernahme nennt das Muster
[`flow/patterns/finalize.toml`](../src/ki_dev/flow/patterns/finalize.toml);
[`ops/git/__init__.py`](../src/ki_dev/ops/git/__init__.py) bindet die
Operationen an `RepositoryFinalizer` in
[`ops/git/finalizer.py`](../src/ki_dev/ops/git/finalizer.py), den
`_finalizer` in `runner/cli.py` aus der Profiltabelle `finalization`
baut (weiterreichend).

1. **Arbeitsstand vor dem Review:** `prepare_review`, aufgerufen in
   [`flow_ops/review/answers.py`](../src/ki_dev/flow_ops/review/answers.py),
   führt zu `checkpoint_git_step` in
   [`deltas/git_changes.py`](../src/ki_dev/deltas/git_changes.py):
   `git add -A` und, nur bei Änderungen, `git commit`.
2. **Einfrieren und Prüfen:** `freeze` und `verify` prüfen sauberen
   Stand, geprüften Commit, gemeinsames Repository und Zielreferenz.
3. **Finaler Commit:** `finalize_history` baut mit `git commit-tree` aus
   dem geprüften Baum einen Commit auf dem Basiscommit, mit der Zeile
   `Generated-by: ki-dev (<Lauf>)`.
4. **Übernahme:** `integrate` führt `git merge --ff-only` im
   Zielarbeitsbaum `target_workdir` aus.

**Ausführende Stelle:** Laufdaten schreibt `run_store.py`, einen
Arbeitsordner `workdir_cli.py`, den Commit im Arbeitsbaum
`checkpoint_git_step`, finalen Commit und Übernahme
`ops/git/finalizer.py`. `freeze` und `verify` prüfen nur,
`runner/history.py` liest nur, `runner/worktree_base.py` erfasst nur.
