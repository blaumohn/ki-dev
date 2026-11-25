# Agent-Container betreiben

Die [Container-Anleitung](README.md) führt zum ersten Start.

## Image und Build-Caches

Der [Dockerfile](Dockerfile) installiert Codex und Claude Code über npm
und ki-dev aus den Projektquellen in die Image-venv. Er baut `bd` aus
`BD_REPOSITORY` und `BD_COMMIT` mit CGO für Embedded Dolt und dem Build-Tag
`gms_pure_go`. Das Dolt-CLI kommt als Release-Binary nach `/usr/local/bin/dolt`.
Die Architektur folgt `TARGETARCH`, ersatzweise `dpkg --print-architecture`.

Die [Werkzeugversionen](../../src/ki_dev/tool-versions.json) sind die
einzige gepflegte Quelle für die Image- und Werkzeugversionen, die
Beads-Quelladresse samt Commit und die Prüfsummen. Python-Code und Tests
lesen dieselbe mitgelieferte Datei. Sie ist auch für den geprüften
Versionsstand maßgeblich. Die Download-Adressen im Dockerfile verwenden
die Versionsangaben aus dieser Datei.

Das Startskript übergibt die Angaben für den Image-Build als Build-Argumente
und bricht bei fehlenden oder ungültigen Werten vor dem Build ab. Es kopiert
die benötigten Quellen in einen temporären Build-Kontext. Versionswechsel
separat committen, das Image neu bauen und die betroffenen Tests ausführen.

`./scripts/agent-container image` zeigt ohne Docker den verwendeten Tag:
`ki-dev-agent:v-<Prüfsumme der Build-Argumente>`. Gleiche Werkzeugversionen
ergeben denselben Tag; ein Versionswechsel erhält einen anderen. Mit
`KI_DEV_AGENT_IMAGE` lässt sich das Image ausdrücklich überschreiben.
Die installierte Runtime übergibt den Tag aus ihren eigenen Versionen an
den Launcher. Der Tag kennzeichnet die Werkzeugversionen, nicht den im
Image enthaltenen ki-dev-Quellstand des bauenden Checkouts.

Paket-Downloads beim Image-Bau landen in BuildKit-Cache-Mounts, je
Paketverwalter einer (`id=npm`, `id=pip`, Go über seine Zielpfade). Sie
liegen im Builder, bei Colima also in der VM, und weder im Image noch im
laufenden Container. Anzeigen und begrenzen:
`docker buildx du --filter type=exec.cachemount`,
`docker buildx prune --filter type=exec.cachemount --keep-storage 5GB`.

Ein erneuter Build desselben Tags lässt das vorige Image namenlos
(`<none>`) zurück, je mehrere GB. Nach einem erfolgreichen Build entfernt
das Skript deshalb namenlose
Images mit dem Label `ki-dev.image=agent` (`docker image prune`); eines,
das ein Container noch benutzt, auch ein beendeter, bleibt bis zu dessen
Entfernen. Scheitert das Aufräumen, gilt der Build trotzdem.
`make readme-check` hält es mit seinem Prüfimage ebenso
(`ki-dev.image=readme-check`).

## Beads-Entwicklung unter `/beads`

Die Go-Version ist mit der `toolchain` aus `beads/go.mod` abzustimmen,
die golangci-lint-Version mit der beads-CI. Go wird per sha256 geprüft,
golangci-lint aus den Quellen gebaut. `GOTOOLCHAIN=local` verhindert Nachladen anderer Toolchains.
Modul- und Build-Cache (`~/go/pkg/mod`, `~/.cache/go-build`) liegen als
Host-Ordner unter `${XDG_CACHE_HOME:-~/.cache}/agent-container`, siehe
[Volumes, Reset und Prune](#volumes-reset-und-prune).

Liegt `../beads` neben diesem Repo, bindet das Startskript es über
[`compose.beads.yaml`](../../compose.beads.yaml) unter `/beads` ein, im
Worktree-Modus schreibgeschützt. Von `/workspace` aus funktioniert damit
`cd ../beads`. Ein anderer Pfad:
`KI_DEV_AGENT_BEADS_REPO=/pfad/zu/beads ./scripts/agent-container shell`.

### Erster Linux-Build von bd

Bei `lint.max-chars` genügt das im Agent-Image gebaute `bd`, wenn das
Image-Label `ki-dev.bd-commit` dem gepinnten `BD_COMMIT` entspricht.
Ein vorhandener lokaler Linux-Build steht weiterhin unter `/beads` zur
Verfügung. Bei fehlendem oder abweichendem Label braucht der Start eine
ausführbare `.build/linux/bd` im eingebundenen Beads-Checkout. Ein mit
`./scripts/agent-container build` neu gebautes Image erhält das Label.

Klone bei Bedarf `BD_REPOSITORY` neben ki-dev und checke `BD_COMMIT` aus.
Beide Werte stehen in den [Werkzeugversionen](../../src/ki_dev/tool-versions.json).
Ein eigener Entwicklungsstand braucht die Go-Toolchain des Images und
Unterstützung für `lint.max-chars`.

Starte für den ersten Linux-Build das Agent-Image direkt aus dem ki-dev-Checkout.

```bash
beads_repo=$(cd "${KI_DEV_AGENT_BEADS_REPO:-../beads}" && pwd -P)
docker run --rm --mount "type=bind,source=$beads_repo,target=/beads" \
  --workdir /beads "$(./scripts/agent-container image)" \
  bash -c 'source .buildflags && mkdir -p .build/linux && go build -o .build/linux/bd ./cmd/bd'
```

Für spätere Builds eines lokalen PR öffne `./scripts/agent-container shell`
im Standardmodus und baue dort mit den geteilten Go-Caches.

```bash
cd /beads
source .buildflags
go build -o .build/linux/bd ./cmd/bd
hash -r
command -v bd  # /beads/.build/linux/bd
cd /workspace
bd version
bd lint
```

Der Dev-Build liegt im beads-Checkout unter `.build/linux/bd`, nicht im
Home. `compose.beads.yaml` setzt `/beads/.build/linux` im PATH direkt hinter
`/opt/agent-bin`, also vor `/usr/local/bin` und `~/go/bin`; Agenten und
Skripte verwenden damit den lokalen Build als `bd`. Der PATH wiederholt
sonst den Image-PATH aus dem Dockerfile; ein Test hält beide gleich. Login-
Shells (`bash -lc`, so ruft Codex Befehle auf) setzt `/etc/profile` den PATH
zurück; der Entrypoint sichert ihn daher als `KI_DEV_AGENT_PATH`, und
`/etc/profile.d/ki-dev-agent-path.sh` stellt ihn wieder her. Das
Startskript trägt `.build/` in die `info/exclude` des beads-Checkouts ein
(auch bei einem Worktree), damit `git status` dort sauber bleibt. Compose
bindet nur die Quellen ein und baut beim Start nichts. Änderungen im
Checkout werden nach erneutem `go build` wirksam. Der Build im Image folgt
dem festgelegten Commit.
Für Repos, deren Konfiguration keinen lokalen Build verlangt, gilt ohne
`.build/linux/bd` das `bd` aus dem Image unter `/usr/local/bin/bd`.
Die bd-Warnung
„multiple 'bd' binaries found in PATH“ ist dabei erwartet: Sie nennt den
Dev-Build als verwendet.

Der lokale Build bleibt im Checkout auch nach einem Image-Neubau erhalten.
Vor einem Wechsel zurück zu `/usr/local/bin/bd` prüfen, ob dessen Version
das aktuelle Datenbankschema unterstützt. Ein neuerer Entwicklungsstand kann
die Datenbank bereits migriert haben; eine Schemawarnung nicht umgehen.

## Referenzordner schreibgeschützt einbinden

Mit `--mount-ro PFAD` lassen sich vorhandene Ordner direkt zum Lesen
einbinden. Die Option ist für mehrere Ordner wiederholbar:

```bash
./scripts/agent-container --mount-ro ../beispiel-repo --mount-ro /pfad/zu/doku shell
./scripts/agent-container --mount-ro=../beispiel-repo run ls /references/beispiel-repo
```

Jeder Ordner erscheint schreibgeschützt unter `/references/<Ordnername>`.
Relative Pfade beziehen sich auf das aktuelle Host-Verzeichnis; Pfade mit
Leerzeichen in Anführungszeichen setzen. Symlinks werden aufgelöst; der
Name des Zielordners bestimmt den Container-Pfad. Unterschiedliche Ordner
mit demselben Namen werden abgelehnt, wiederholte identische Pfade nur
einmal eingebunden. Fehlende Ordner, `/` und Pfade mit Doppelpunkt werden
abgelehnt.

Es braucht keine YAML-Datei; für diese Ordner werden keine Abhängigkeiten
installiert und keine Builds gestartet. Die Option gilt für `shell` und
`run` und lässt sich mit `--mount` und `--fresh` kombinieren. Ein bereits
vorhandenes Agent-Image genügt, ein Image-Neubau ist dafür nicht nötig.

## Weitere Nachbar-Repos per `--mount`

Weitere Nachbar-Repos werden je Aufruf gewählt, nach dem Muster von
`docker buildx build --platform a,b`: `-m`/`--mount` ist wiederholbar und
nimmt kommagetrennte Namen; eindeutige Präfixe genügen (wie bei
`getopt_long`). `NAME` wendet die Compose-Datei `NAME.yaml` aus dem
benutzereigenen Ordner an:

```text
${XDG_CONFIG_HOME:-~/.config}/ki-dev/agent-container/mounts/NAME.yaml
```

Welche Repos jemand einbindet, ist Benutzersache und steht deshalb nicht im
VCS. Der Ordner liegt außerhalb des Checkouts, damit neue Worktrees,
`git clean -fdX` und Neuklonen ihn nicht verlieren. Für eine neue Datei die
Vorlage kopieren und Name und Pfad ersetzen:

```bash
dir="${XDG_CONFIG_HOME:-$HOME/.config}/ki-dev/agent-container/mounts"
mkdir -p "$dir" && cp docker/agent/mount.example.yaml "$dir/mdman.yaml"
./scripts/agent-container mounts                 # Namen, Ziele, Quellen
./scripts/agent-container -m mdman,mdman-ai shell
./scripts/agent-container --mount=lebens run ls /lebenslauf-web-vorlage
```

`mounts` zeigt je Datei das erste `target:` und `source:` und meldet einen
fehlenden oder leeren Ordner ausdrücklich.
Quellpfade absolut angeben: Compose löst relative Pfade gegen den
ki-dev-Checkout auf, und der liegt je Worktree woanders. Unbekannte oder
mehrdeutige Namen brechen mit Exit 2 ab; fehlt ein gewähltes Repo, bricht
Compose ab. Erzeugte Ordner eines Repos können per `tmpfs` aus dem
Host-Checkout herausgehalten werden, siehe Vorlage.

### Repo-Vertrag `x-ki-dev`

Eine Mount-Datei darf zusätzlich beschreiben, welche Paketverwalter das
eingebundene Repo nutzt, aus welchen Eingabedateien sie installieren und
wohin. Das Compose-Erweiterungsfeld steht neben der Einbindung; Compose selbst
ignoriert es:

```yaml
x-ki-dev:
  repo: /lebenslauf-web-vorlage   # Container-Pfad, ein target dieser Datei
  deps:
    - {manager: npm,      inputs: [package.json, package-lock.json], install: node_modules}
    - {manager: composer, inputs: [composer.json, composer.lock],    install: vendor}
```

Fehlt `x-ki-dev`, bleibt es beim reinen Einbinden. Ein vorhandener Vertrag
wird vor jedem `shell`/`run` geprüft; ist er ungültig, bricht das Skript mit
Exit 2 ab, bevor Docker startet. Die Meldung nennt Datei und Feldpfad, etwa
`lebens.yaml: x-ki-dev.deps.0.manager: unbekannter Wert`. Geprüft werden:
bekannter `manager` (`npm`, `composer`), nichtleere `inputs`, die im Repo
vorhanden sind, `install` und `inputs` relativ und innerhalb von `repo`,
kein doppelter `install`-Pfad, `repo` ist ein Bind-`target` der Datei.

Zuständig ist `src/ki_dev/agent_repo_contract.py` (JSON Schema plus benannte
Prüfungen). Die YAML-Datei liest `docker compose config`; der Vertrag sieht
damit dieselbe Syntax, Interpolation und Pfadauflösung wie der echte Lauf,
ohne eigene YAML-Bibliothek. Von Hand:

```bash
PYTHONPATH=src ./.venv/bin/python -m ki_dev.agent_repo_contract \
  --project-directory . "$dir/lebens.yaml"
```

Die Ausgabe ist der normalisierte Vertrag als JSON. Mit `--agent` sind
höchstens ein Repo mit `deps` erlaubt, sonst Exit 2; das Skript verwendet
diesen Modus erst mit `--agent` (ki-dev-ablauf-d51). Der Dateiname ohne
`.yaml` ist der Repo-Name; Volumes und Images aus einem Vertrag tragen
das Label `ki-dev.repo=<NAME>`; für npm-Verzeichnisse siehe
[Volumes, Reset und Prune](#volumes-reset-und-prune).

## Volumes, Reset und Prune

| | Dev (Standard) | Test (`--fresh`) |
| --- | --- | --- |
| Home `/home/agent` | Volume `ki-dev-agent-<key>-home` | anonymes Volume |
| `/workspace/.venv` | Volume `ki-dev-agent-<key>-venv` | anonymes Volume, frisch aus dem Image |
| npm-`install` aus `x-ki-dev` | Volume `ki-dev-repo-<NAME>-<install>-<hash>` | tmpfs |
| `~/.cache/go-build` | Host-Ordner `go-build` | anonymes Volume |
| `~/.npm`, `~/.cache/pip`, `~/go/pkg/mod` | Host-Ordner, geteilt | Host-Ordner, geteilt |

`<key>` ist eine Prüfsumme des Checkout-Pfads des installierten Launchers.
Im Dev-Modus teilen alle Läufe desselben installierten Launchers dessen Home-
und venv-Volume, auch im Worktree-Modus. Der Dev-Modus verhält sich wie eine
lokale Entwicklungsumgebung. Home, venv und `node_modules` bleiben zwischen
Läufen erhalten. Mit `--fresh` verschwinden die temporären Volumes und tmpfs
mit dem Container (`run --rm`). Die Host-Bind-Mounts, etwa der Checkout und
die Anmeldeverzeichnisse, gelten weiterhin. Der lokale `go-build`-Ordner
wird im Testmodus durch ein anonymes Volume ersetzt.

```bash
./scripts/agent-container --fresh -m lebens run bash -c 'cd /lebenslauf-web-vorlage && npm ci'
./scripts/agent-container -m lebens reset
```

**Download-Caches** (npm, pip, go mod) liegen als Host-Ordner unter
`${XDG_CACHE_HOME:-~/.cache}/agent-container/` und werden über alle Repos,
Checkouts und beide Modi geteilt. Das Skript legt sie vor dem Start an
(sonst legte Docker sie als root an). Daneben liegt `go-build`, der erzeugte
Go-Build-/Testcache des Dev-Modus, und `compose/` mit den je Lauf erzeugten
Compose-Dateien für `node_modules` (`deps-<PID>.json`; Dateien beendeter
Läufe entfernt der nächste Start).

**node_modules fremder Repos:** Für jeden npm-Eintrag eines Repo-Vertrags
(`x-ki-dev`) hängt im Dev-Modus ein Named Volume über
`<repo>/<install>`, mit Label `ki-dev.repo=<NAME>`. Der Hash über Name und
`install` trennt Pfade mit gleichem lesbarem Teil (`packages/ui` und
`packages-ui`). Das Volume ist Linux-eigen,
der Mac-Stand im Checkout bleibt unberührt. npm erkennt geänderte Lockfiles
über `node_modules/.package-lock.json`. Damit das Volume beim Anlegen nicht
root gehört, hängt es zusätzlich an einem leeren, agent-eigenen Platz
`/opt/agent-volume-seed/<n>` des Images; Docker übernimmt dessen Besitzer.
Es gibt 8 Plätze, also höchstens 8 solche Verzeichnisse je Lauf. Im
Testmodus ist das Verzeichnis ein tmpfs mit dem Container-Benutzer als
Eigentümer. `npm ci` installiert frisch aus
dem geteilten Cache.

### Reset und Prune

**reset** entfernt die Home- und venv-Volumes dieses Checkouts sowie mit
`-m NAME` die Volumes mit Label `ki-dev.repo=NAME`; Download-Caches und
go-build bleiben. Anlass: Drift im Home (etwa `pip --user`-Pakete) oder eine
veraltete venv nach einem Image-Neubau. Fehlende Volumes werden übersprungen;
läuft noch ein Container, bricht `reset` mit Hinweis ab.

**prune** entfernt Home- und venv-Volumes anderer Checkouts, deren Pfad es
nicht mehr gibt, etwa nach Umbenennen des Repos oder Löschen eines
Worktrees. Aus `<key>` lässt sich der Pfad nicht zurückrechnen; jeder Start
im Dev-Modus hält ihn deshalb in
`${XDG_STATE_HOME:-~/.local/state}/ki-dev/agent-container/checkouts/<key>`
fest. `prune` listet die Kandidaten mit Pfad und fragt nach; `--yes`
entfernt ohne Rückfrage und ist ohne Terminal nötig. Nur aufgeführt, nicht
angefasst werden Volumes, an denen noch ein Container hängt, und Volumes
ohne Eintrag (vor dieser Aufzeichnung oder ohne Skript angelegt). Die
Volumes des eigenen Checkouts sind nie Kandidaten.

```bash
./scripts/agent-container prune
```

## Anmeldedaten im Container

Docker bindet `.claude`, `.codex` und `.gemini` schreibbar unter
`/home/agent` ein. `KI_DEV_AGENT_AUTH_HOME` setzt die gemeinsame Quelle
aller drei Verzeichnisse, etwa für einen separaten Satz Anmeldedaten.
Das Startskript übernimmt die dateibasierte Anmeldung über die Mounts.
API-Key-Variablen werden standardmäßig ausgelassen. Schlüssel bleiben
außerhalb des Images.

```bash
KI_DEV_AGENT_AUTH_HOME=/pfad/zum/anmeldeordner ./scripts/agent-container shell
```

Falls vorhanden, liegt `~/.claude.json` schreibgeschützt unter
`/run/claude-host.json`. Der Entrypoint kopiert die Datei ins Container-Home,
wenn sie dort fehlt. Mit `--fresh` geschieht das bei jedem Start.

Codex legt seine SQLite-Datenbanken im Container unter
`/home/agent/.local/state/codex` ab (`CODEX_SQLITE_HOME` in
`compose.yaml`). Öffnen Host und Container dieselbe Datenbank, wirken die
Sperren von SQLite nicht über die Grenze zur VM; Codex meldet dann
„SQLite quick check detected corruption“ und baut die Datei neu auf
(Sicherungen unter `~/.codex/db-backups`). Die Sitzungen unter
`~/.codex/sessions` bleiben geteilt; Codex trägt sie beim Start in die eigene
Datenbank ein, `codex exec resume ID` findet sie also weiter.

Der `.gemini`-Mount bleibt bei Container-Neustarts, `--fresh` und `reset`
erhalten. Eine separat bereitgestellte Antigravity CLI (`agy`) verwendet
ihre eigene Konfiguration und startet direkt. Ihre OAuth-Datei
`~/.gemini/antigravity-cli/antigravity-oauth-token` bleibt auf dem Host;
Token-Erneuerungen des Containers werden in dasselbe Verzeichnis geschrieben.
Die Konfiguration liegt unter `~/.gemini/antigravity-cli/settings.json`.
Mit einem Image, das `agy` bereitstellt, prüft
`./scripts/agent-container run agy --help` den CLI-Start.
Die [Launcher](#container-konfiguration) gelten für Codex und Claude.
## Ausführung

- Ohne `--workdir` liegt der Checkout einschließlich `.beads` schreibbar
  unter `/workspace`. Compose überdeckt den Pfad der Ausführungsrichtlinie
  mit einem schreibgeschützten Mount.
- Home und Linux-`.venv` liegen im Dev-Modus in eigenen Volumes pro
  Repositorypfad ([Volumes](#volumes-reset-und-prune)).
  Die macOS-`.venv` wird überdeckt und nicht überschrieben.
- Der Container läuft als Benutzer mit UID/GID des Build-Benutzers.
- Python lädt über `PYTHONPATH=/workspace/src` den aktuellen Repo-Code;
  im Worktree-Modus mit `src/` gilt `PYTHONPATH=<workdir>/src`.
  Bei geänderten Abhängigkeiten Image neu bauen und die Dev-Volumes mit
  `./scripts/agent-container reset` erneuern.
- Die Launcher setzen die Container-Defaults aus der
  [Ausführungsrichtlinie A](#container-konfiguration) vor die Aufrufargumente.
  Schreibzugriff auf Repo und Git richtet sich im Worktree-Modus nach
  den [Rollenrechten](#worktree-modus---workdir).
- Claude lädt ausschließlich eine pro Aufruf erzeugte Settings-Datei (siehe
  „Container-Konfiguration“). Andere Benutzer-/Projekt-Settings und deren
  Sperr-Hooks bleiben deaktiviert. Die leere CLAUDE.md und die Projektdaten
  bleiben verfügbar. Den Einstiegskontext liefert die Übergabe von
  `ki-dev -f NAME start`. Codex-Hooks sind abgeschaltet;
  die Host-Verzeichnisse `~/.codex/rules` und `~/.claude/rules` sowie
  `/workspace/.claude` werden mit leeren tmpfs überdeckt.
  Die Host-Dateien bleiben unverändert.
  Beads-Kontext bei Bedarf über `bd prime` laden.
- Compose gibt dem Container Netzwerk für Modellzugriff und Paketinstallation.
  Der Docker-Socket bleibt beim Host. Die
  [Anmeldedaten](#anmeldedaten-im-container) werden als Host-Mounts eingebunden.
  Mit einem schreibbaren Repo-Mount kann der Prozess das Repo ändern oder löschen.

Die [Codex-Dokumentation](https://developers.openai.com/codex/security)
beschreibt diese Ausführung für Umgebungen mit externer Isolation.

## Worktree-Modus (`--workdir`)

`ki-dev` startet Agenten und Prüfbefehle über das Profilfeld `[container]` so:

```bash
scripts/agent-container --workdir /pfad/bau --name NAME --env VAR run claude ARGS
scripts/agent-container stop NAME    # entfernt den Container, auch wenn er fehlt
```

Host und Container teilen den Pfad des Worktrees. `bau/.git`, Sitzungsordner
unter `~/.claude/projects` und eingebundene Profilpfade brauchen deshalb
keine Übersetzung. Der Host misst Kontext und Kontingent wie sonst.

Für `worktree = "read"` ergänzt der Runner `--workdir-readonly`: Worktree
und Git-Verzeichnis sind dann schreibgeschützt; nur `<git_dir>/ki-dev-calls`
bleibt für Prompt, Schema und Ausgabe schreibbar. Die Option benötigt `run`.

| Pfad | Im Container |
| --- | --- |
| Worktree und gemeinsames Git-Verzeichnis (`git-common-dir`) | gemäß Worktree-Recht, bei `read` mit schreibbarem `ki-dev-calls` |
| Git-Konfiguration, Hooks und der `.git`-Pfad des Worktrees sowie `commondir` und `gitdir` | schreibgeschützt |
| `/beads`, `/opt/agent-settings/model` | schreibgeschützt |
| `.beads` | gemäß Beads-Recht, bei `read` als flüchtige Kopie |
| Hauptcheckout bei einem getrennten Worktree, Runner und Laufdaten | außerhalb der eingebundenen Arbeitsverzeichnisse |
| `/workspace` | tmpfs mit eingebundener `.venv` und Ausführungsrichtlinie |

Der Ablauf legt `beads` und `worktree` unter `[roles.NAME]` fest.
Für die mitgelieferten Abläufe `implement` und `investigate` gelten diese
Rollenrechte.

| Ablauf | Rolle | `beads` | `worktree` |
| --- | --- | --- | --- |
| [`implement`](../../src/ki_dev/flow/implement.toml) | `worker` | `read` | `write` |
| `implement` | `review` | `read` | `read` |
| [`investigate`](../../src/ki_dev/flow/investigate.toml) | `worker` | `read` | `read` |
| `investigate` | `review` | `read` | `read` |

- `beads = "none"` lässt den Beads-Mount aus. Ist der Hauptcheckout selbst
  der Arbeitsordner, verdeckt ein schreibgeschütztes tmpfs dort `.beads`.
- `beads = "read"` erzeugt im Laufordner eine Kopie, die der Launcher am
  ursprünglichen Repo-Pfad schreibbar einbindet. Embedded Dolt kann so LOCK
  und Journal öffnen. Änderungen bleiben in der Kopie. Das Gerüst entfernt
  sie bei Laufende, Halt und Fehlern. Beim Fortsetzen entsteht eine neue Kopie.
- `beads = "write"` bindet das Original schreibbar ein. Hooks und
  Konfiguration bleiben bei beiden Beads-Mounts schreibgeschützt.

Der Runner übergibt die ausgewählte Quelle mit `--beads-source DIR` an den
Launcher. Die Übergabe enthält den Bead-Text, Rückmeldungen stehen in
`feedback`. Außerhalb des Worktree-Modus (`agent-container shell`) ist
die Beads-Einbindung schreibbar.

Der Schreibschutz richtet sich gegen Code, den der Host später ausführen
würde: Git-Konfiguration und Hooks gelten auch für Git auf dem Host, und
`~/.local/bin/bd` kann auf den beads-Checkout zeigen. Zusätzlich startet ki-dev
Git auf dem Host ohne Hooks und fsmonitor (`HOST_GIT`). Timeout und Strg-C
entfernen den benannten Container.

Die [schreibbaren Anmeldedaten](#anmeldedaten-im-container) sind auch im
Worktree-Modus eingebunden. Ein Agent kann darin Einstellungen für die
betreffende Host-CLI ändern, etwa Hooks (`aux3`).

## Container-Konfiguration

Die Konfiguration ist in vier Bereiche getrennt. A und B werden als
**Verzeichnisse** eingebunden, nicht als Einzeldateien: Ein Editor, der atomar
speichert (neue Datei, dann Umbenennen), ersetzt die Inode. Ein
Einzeldatei-Bind bliebe auf der alten, gelöschten Inode stehen
(„Settings file not found … (deleted)“); ein Verzeichnis-Bind zeigt die neue
Datei sofort.

| Bereich | Quelle (Host) | Im Container | Schreibrechte |
| --- | --- | --- | --- |
| A Ausführungsrichtlinie | `docker/agent-settings/access/policy.json` | `/opt/agent-settings/access/` | nur Host; im Container read-only, auch unter `/workspace/docker/agent-settings/access` |
| B Modellparameter | `docker/agent-settings/model/claude.json`, `codex.json` | `/opt/agent-settings/model/` | schreibbar im Standardmodus, dort schreibgeschützt im Worktree-Modus |
| C Lokale Regeln | – | tmpfs über `~/.claude/rules`, `~/.codex/rules`, `/workspace/.claude` | nur flüchtig im Container |
| D Anmeldung | `~/.claude`, `~/.codex`, `~/.gemini`, optional `~/.claude.json` | `/home/agent/.claude`, `/home/agent/.codex`, `/home/agent/.gemini`; `/run/claude-host.json` | Ordner schreibbar zur Token-Erneuerung, optionale Datei schreibgeschützt |

**A** enthält die Container-Defaults; der Launcher (`agent_cli.py`) reicht
sie ohne eigene Werte durch:

- `claude.args`: stehen vor den Aufruf-Argumenten
  (`--dangerously-skip-permissions --setting-sources ""`).
- `claude.settings`: werden in die erzeugte Claude-Settings-Datei übernommen
  (`skipDangerousModePermissionPrompt`, `disableAllHooks`,
  `autoMemoryEnabled: false`, `idleCompaction: false`,
  `remoteControlAtStartup: false`). `idleCompaction` aus: Claude fasst
  ruhende Sitzungen nicht zusammen, der Kontextverbrauch bleibt sichtbar;
  die Kontextgrenze setzt ki-dev.
- `codex.args`: `--dangerously-bypass-approvals-and-sandbox`.
- `codex.config`: werden als `-c key=value` übergeben (`features.hooks=false`).

Neue Schlüssel in A brauchen keine Launcher-Änderung. Geprüft wird nur die
Struktur (Abschnitte, Listen, Objekte, TOML-Skalare bei Codex).

Agenten sind angewiesen, A in Ruhe zu lassen. Prozesse im Container können
die Datei lesen. Beide Mounts sind schreibgeschützt. A enthält keine
Geheimnisse.

**B** enthält ausschließlich diese Schlüssel; alles andere wird abgelehnt:

- Claude: `model`, `effortLevel` (`low`/`medium`/`high`/`xhigh`),
  `modelSettings.<modell>.effortLevel`, `advisorModel`, `language`.
  Alle Schlüssel sind im Schema von Claude Code 2.1.272 vorhanden.
  `language` (Antwortsprache) liegt bewusst in B: Die Einstellung betrifft nur
  die Modellausgabe, nicht die Ausführungsrichtlinie. `maxEffortLevel` ist
  nicht erlaubt, weil es explizite `--effort`-Werte des Aufrufers deckeln würde.
- Codex: `model`, `model_reasoning_effort`.

**D** bleibt außerhalb des Repositorys. Tokens gehören weder nach A noch nach B.

### Auswertung und Priorität

Bei jedem regulären `claude`-/`codex`-Aufruf liest und validiert der Launcher A
und B neu. Aufrufe zur Anmeldung und Diagnose (`auth`, `login`, `logout`,
`doctor`, `--help`, `--version`) werden unverändert durchgereicht und lesen A/B
nicht.

1. **Aufruf-Argumente** stehen hinter den Defaults und überschreiben sie,
   auch A (z. B. `--settings`, `--setting-sources`, `-c features.hooks=true`).
   Das ist gewollt: A ist ein Vorschlag der Container-Schicht, keine Sperre.
2. **Explizite Aufruferwerte** schlagen B. Für jeden gesetzten Wert lässt der
   Launcher den entsprechenden B-Default weg, statt einen zweiten,
   widersprüchlichen Wert zu erzeugen:
   - Claude: `--model` ersetzt `model`; `--effort` ersetzt `effortLevel` und
     `modelSettings`.
   - Codex: `-m`/`--model` ersetzt `model`; `-c`/`--config` mit `model` oder
     `model_reasoning_effort` ersetzt den jeweiligen Wert; `-p`/`--profile`
     und `--oss` ersetzen beide Werte.
   - Erkannt werden die Formen `OPTION WERT` und `OPTION=WERT`.
3. **B** gilt für alle übrigen Werte.

Ungültiges oder fehlendes A/B (kein JSON, unbekannte Schlüssel, falsche Typen,
ungültiger Effort) bricht den Aufruf mit `agent-cli: <datei>: <grund>` ab.
Dann wird keine Konfiguration erzeugt oder verwendet.

- **Claude:** Der Launcher schreibt A+B pro Aufruf nach
  `/opt/agent-settings/generated/claude-<pid>-<zufall>.json` (erst temporär,
  dann atomar umbenannt) und startet `claude --setting-sources ""
  --settings <datei>`. `generated/` liegt nur im Container-Dateisystem, gehört
  dem Containerbenutzer (Modus 700) und hat keinen Host-Mount. Parallele
  Aufrufe erhalten getrennte Dateien. Dateien beendeter Aufrufe werden beim
  nächsten Aufruf entfernt; alle verschwinden mit dem Container.
- **Codex:** Keine erzeugte `config.toml`. A und B gehen als TOML-kodierte
  Overlays (`-c features.hooks=false -c model="…"`) vor die
  Aufruferargumente.
- Es wird nichts nach `~/.claude/settings.json` oder `~/.codex/config.toml`
  geschrieben; diese liegen im Host-Mount. Erzeugte Dateien werden nie nach B
  zurückgeschrieben. Dauerhafte Modelländerungen erfolgen in B.

### Wann Änderungen wirken

- Bearbeite B auf dem Host oder im Standardmodus im Container. Die Änderung
  gilt ab dem nächsten `claude`-/`codex`-Aufruf. Bereits laufende Sitzungen
  behalten ihre Werte.
- Bearbeite A auf dem Host. Die Änderung gilt ab dem nächsten Aufruf.
- Änderungen an eingebauten Dateien wie `agent_cli.py` und am Dockerfile
  erfordern einen neuen Build. Änderungen an Mounts und ein neues Image
  gelten beim nächsten Containerstart.

### Reichweite gegenüber ki-dev

`ki_dev.adapter.executors.contract.TurnRequest` verlangt `model` und `effort` ohne
Default. Der Claude-Adapter übergibt `--model` und `--effort`, der
Codex-Adapter `--model` und `-c model_reasoning_effort=…`. Nach Punkt 2 lässt
der Launcher deshalb die B-Werte für Modell und Effort bei automatisierten
ki-dev-Läufen immer weg (Test `test_ki_dev_turn_values_beat_defaults`).
**B ist kein Stellhebel für ki-dev-Läufe**; dort gelten die Werte aus dem
`TurnRequest`. B dient als Default für manuelle und interaktive Aufrufe
(z. B. `claude` in `./scripts/agent-container shell`). Übrige B-Werte wie
`language` oder `advisorModel` wirken auch bei ki-dev-Läufen mit Claude.

## Beads

Im Standardmodus verwenden Host und Container dieselbe Dolt-Datenbank.
Beende vor einem Containerlauf laufende `bd`-Zugriffe auf die Datenbank
auf dem Host. Kläre Lock-Fehler, bevor der Agentenlauf startet. Lass
Lock-Dateien aktiver Prozesse bestehen.

```bash
./scripts/agent-container run bd --readonly list --limit 5
```

### Beads-Journal

Das Journal ist ein lokales Git-Repo, in dem jede Beads-Änderung als
eigener Commit landet. So lässt sich der Projektverlauf ohne Dolt lesen.
Die versionierten bd-Hooks `.beads/hooks/on_create`, `on_update` und
`on_close` rufen dafür `python -m ki_dev.beads_journal hook` auf. Danach
steht in `issues/<ID>.json` die letzte Nutzlast des Vorgangs. Die
Commit-Nachricht lautet `<Ereignis> <ID>: <Titel> [<Status>]`;
Zeilenumbrüche in Titel und Status werden dort zu Leerzeichen. Updates
lösen auch Labels, Abhängigkeiten, Kommentare und Typwechsel aus.

Einrichtung, einmal je Klon, auf dem Host oder im Container:

```bash
./.venv/bin/python -m ki_dev.beads_journal init      # oder: init --path P
./.venv/bin/python -m ki_dev.beads_journal status
```

`init` füllt das Journal einmalig aus `bd export` (ohne Memories) in
einem einzigen Commit; auf einem bestehenden Journal arbeitet es nur die
Warteschlange ab. Der Ort steht in `git config ki-dev.beadsJournal`.
Ohne Angabe gilt `.local/beads-journal`. Ein Ort im Repo wird relativ
gespeichert und gilt so auf dem Host und unter `/workspace`
gleichermaßen; ein Ort außerhalb ist im Container nicht eingebunden. Fehlt der Marker `.beads-journal`, endet der
Hook ohne Wirkung; ein Klon ohne Journal bleibt also unberührt.
Für Commits übernimmt das Journal `user.name` und `user.email` des
Projekt-Repos. Eigene Zusätze gehören in ein ausführbares
`.beads/hooks/on_<ereignis>.local`, das dieselben Argumente und dieselbe
stdin erhält. Voraussetzung ist git >= 2.32 (`commit --trailer`).

Wiederanlauf: Jeder Hook legt sein Ereignis zuerst in die Warteschlange
`<journal>/.queue.db` (persist-queue) und arbeitet sie dann unter der
Sperre ab, bis sie leer ist. Jeder Commit trägt den Trailer
`Journal-Event: <Queue-ID>`. Wird ein Hook zwischen Commit und
Bestätigung getötet, erkennt der nächste Lauf den Commit am Trailer und
committet nicht doppelt. Stirbt er während git schreibt, entfernt der
nächste Lauf die verwaisten Sperrdateien (`.git/index.lock`,
`.git/HEAD.lock`, `.git/packed-refs.lock`, `.git/refs/**/*.lock`) und
committet das Ereignis genau einmal. Automatische git-Wartung
(`gc --auto`, `maintenance run --auto`) ist für Journal-Commits
abgeschaltet: Sie liefe losgelöst weiter, und der Wiederanlauf hielte
ihre aktive Sperre für verwaist. Lose Objekte sammeln sich deshalb an;
`git gc` im Journal nur ausführen, wenn keine Hooks laufen können. Ist die Sperre 5 s belegt, bleibt das Ereignis liegen;
der Halter oder der nächste Hook committet es.

```bash
./.venv/bin/python -m ki_dev.beads_journal status   # arbeitet zuerst ab
./.venv/bin/python -m ki_dev.beads_journal drain    # nur abarbeiten
```

`status` zeigt zusätzlich `Warteschlange: N offen` und
`Fehlgeschlagen: N` mit je einer Zeile `#<Queue-ID> <Ereignis> <ID>:
<Grund>`. Dieselbe `#<Queue-ID>` steht in `.errors.log`.

```bash
cd .local/beads-journal
jq -r 'select(.status != "closed") | [.id, .status, .title] | @tsv' issues/*.json
git log -p -- issues/<ID>.json
```

Grenzen:

- Löschungen erzeugen kein Ereignis. Kommentartexte fehlen in der Nutzlast.
- bd startet Hooks asynchron mit 10 s Frist. Die Commits folgen der
  Eingangsreihenfolge der Warteschlange, nicht garantiert der
  Ereignisfolge. Trifft eine ältere Nutzlast verspätet ein, überschreibt
  sie die Datei nicht. Sie ergibt einen leeren Commit mit dem Vermerk
  ` (verspätet)`.
  Verglichen wird `updated_at` in ganzen Sekunden, Bruchteile werden
  abgeschnitten: bd liefert sie nur bei create, danach die Sekunde aus
  der DB. Innerhalb derselben Sekunde entscheidet die Reihenfolge der
  Warteschlange; Vertauschungen dort bleiben unerkannt (akzeptierte
  Präzisionsgrenze).
- Ungültige Nutzlast wird als fehlgeschlagen vermerkt, mit Feldpfad und
  ohne Rohwerte. Ein git-Fehler lässt das Ereignis in der Warteschlange;
  der nächste Lauf versucht es erneut. Gründe stehen in
  `<journal>/.errors.log`.
- `.queue.db` gehört zum Journal. Wer sie löscht, verliert offene
  Einträge, und neue Queue-IDs gelten fälschlich als schon committet.
- Die Sperre ist ein `flock`. Zwischen Host und Container über
  virtiofs ist sie unzuverlässig. Deshalb gilt auch hier: keine
  gleichzeitigen bd-Prozesse auf Host und Container (siehe oben).
- persist-queue betreibt die Warteschlange fest im WAL-Modus. Nach einem
  Abbruch bleiben `.queue.db-wal` und `.queue.db-shm` liegen. Ob ein
  anschließender Wechsel zwischen Host und Container über virtiofs
  sauber weiterläuft, ist noch ungeprüft (offenes Prüfrisiko).
- Ins Journal schreibt nur dieses Werkzeug. Solange Hooks laufen können,
  dort kein manuelles `git commit`, `reset` o. Ä. ausführen.
- Abhängigkeiten sind `filelock` und `persist-queue`. Das Host-venv
  braucht dafür `./.venv/bin/pip install -e .`. Für den Container ist
  ein Rebuild nötig (`./scripts/agent-container build`), danach die
  veraltete venv per `reset` erneuern (siehe oben). Fehlt eine davon,
  scheitert der Hook; bd verwirft den Fehler stillschweigend.
- Ein vor dem Wiederanlauf angelegtes Journal führt `.queue.db*` nicht
  in seiner `.gitignore`; `git status` zeigt die Dateien dort als
  ungetrackt. Das stört die Hooks nicht (sie stagen gezielt).

### Direkter Dolt-Zugriff

Das Dolt-CLI liegt im Image und arbeitet auf demselben Verzeichnis wie bd:
`/workspace/.beads/embeddeddolt/ki_dev_ablauf`. Dolt arbeitet relativ zum
aktuellen Verzeichnis, deshalb zuerst dorthin wechseln:

```bash
./scripts/agent-container run bash -lc 'cd /workspace/.beads/embeddeddolt/ki_dev_ablauf \
  && dolt sql -q "SHOW TABLES"'
```

Es läuft **kein** Dolt-Server als eigener Compose-Dienst. Das wäre ein zweiter
dauerhafter Schreiber auf derselben Datenbank; das CLI ist stattdessen ein
kurzlebiger Prozess, den der Bedienende steuert. Es gilt dieselbe Regel wie für
bd: nie gleichzeitig mit einem bd-Prozess auf Host oder Container schreiben.
Lesende Abfragen vor schreibenden bevorzugen und schreibende Änderungen mit
`dolt commit` abschließen, damit `bd` und die Referenzbildung in
`ki_dev.deltas.beads_changes` einen sauberen Dolt-Commit sehen.

Die Identität für `dolt commit` setzt `entrypoint.sh` im Home-Volume, je
Schlüssel nur solange er leer ist (Vorgaben `agent` /
`agent@ki-dev-ablauf.invalid`). Andere Werte über `DOLT_USER_NAME` und
`DOLT_USER_EMAIL` setzen oder im Container einmalig
`dolt config --global --add user.name …` aufrufen; ein so gesetzter Wert bleibt
erhalten und wird nicht wieder überschrieben.

Fachliche Bestätigungspflichten und Laufgrenzen gelten auch im Container.
