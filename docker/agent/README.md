Deutsch · [English](README.en.md)

# Agenten im Docker-Container

Der Agent-Container führt Codex und Claude Code in einer eigenen
Linux-Umgebung aus. `scripts/agent-container` baut das Image und startet es
mit Docker Compose. Im Standardmodus liegt der Checkout schreibbar unter
`/workspace`. Du kannst dort ki-dev ausprobieren oder Tests ausführen.

## Bekannte Grenzen

**Agent startet Agent.** Die Ausführungsrichtlinie setzt Vorgaben beim
Start der CLI. Die CLI-eigenen Sandboxen sind für den Containerbetrieb
deaktiviert. Die Richtlinie ist für Prozesse im Container lesbar und
enthält keine Geheimnisse.

| Aufrufer | Wie der Aufruf zustande kommt |
| --- | --- |
| ki-dev | Der Executor baut den Aufruf mit festen Argumenten. |
| Mensch | Du wählst über `run` oder `shell`, was gestartet wird. |
| Agent im Container | Ein laufender Agent kann einen weiteren CLI-Prozess starten, etwa Claude aus Codex. Beide haben denselben Zugriff auf Anmeldedaten und Netz. |

Für fremde Checkouts und Prompts mit unbekanntem Inhalt kannst du das
[Beispiel mit vorgegebenen Antworten](../../docs/vertiefung.de.md#demo-ohne-modellzugang)
verwenden. Es braucht keinen Modellzugang. Weitere Isolation ist noch
nicht umgesetzt: die CLI-Sandbox im Container und Docker Sandboxes mit
getrenntem Anmelde- und Netzzugriff.

Auch Anmeldeverzeichnisse sind schreibbar. Verwende bei Bedarf über
`KI_DEV_AGENT_AUTH_HOME` eigene Verzeichnisse für den Container, damit ein
Agent Änderungen daran nicht in deine Host-Konfiguration schreibt.

## Voraussetzungen auf dem Host

- Docker mit laufendem Daemon, Compose und Buildx. Der Image-Build lädt
  Basisimages und Werkzeuge aus dem Netz.
- Git sowie Python 3 mit `jsonschema`, bei `--mount` zusätzlich `plumbum`.
  Der Launcher verwendet `.venv/bin/python`, falls vorhanden, sonst `python3`.
- Die Host-Ordner `.claude`, `.codex` und `.gemini` im Benutzerverzeichnis
  oder unter `KI_DEV_AGENT_AUTH_HOME`. Für ungenutzte CLIs reicht ein leerer
  Ordner.
- Optional: ein Beads-Checkout neben `ki-dev` oder unter
  `KI_DEV_AGENT_BEADS_REPO`. Das nötige `bd` bringt das mit
  `./scripts/agent-container build` gebaute Image mit. Einen lokalen
  Linux-Build braucht nur ein Image, dessen Label `ki-dev.bd-commit`
  nicht zum festgelegten Stand passt.

Führe `scripts/agent-container` im geklonten Repository auf dem Host aus.
Im Container (`KI_DEV_AGENT_CONTAINER=1`) bricht das Skript vor dem
Docker-Aufruf mit einem Hinweis ab. Führe dort den gewünschten Befehl
direkt aus, etwa `bd prime` oder `python -m pytest`.

## Image und bd bauen

1. Baue im ki-dev-Checkout das Image. `image` zeigt den Tag für `run` und
   `shell` an.

   ```bash
   ./scripts/agent-container build
   ./scripts/agent-container image
   ```

2. Nur für ein älteres Image ohne passendes Label: Liegt noch kein
   `.build/linux/bd` im Beads-Checkout, baue es mit dem Image. Der
   [erste Linux-Build von bd](betrieb.md#erster-linux-build-von-bd) zeigt
   den Befehl und die Auswahl des Quellstands.

Im Image sind ki-dev, Codex, Claude Code, `bd` und `dolt` installiert.
Die [Image-Details](betrieb.md#image-und-build-caches) erklären Versionen,
Build-Kontext und Caches.

## Anmeldung und Start

Melde dich auf dem Host mit der Agenten-CLI an, die du verwenden möchtest.
Der Container bindet alle drei Anmeldeverzeichnisse unter `/home/agent`
schreibbar ein. Dateibasierte Anmeldungen können dort weiterverwendet und
Tokens erneuert werden. Falls die Anmeldung nur im macOS-Schlüsselbund
liegt, melde dich im Container erneut an.

Prüfe den Start mit `ki-dev --help` oder öffne eine Bash in `/workspace`.

```bash
./scripts/agent-container run ki-dev --help
./scripts/agent-container shell
```

Mit `run codex login status` oder `run claude auth status` hinter
`./scripts/agent-container` prüfst du die jeweilige Anmeldung. Der
[Abschnitt zu Anmeldedaten](betrieb.md#anmeldedaten-im-container) erklärt
`KI_DEV_AGENT_AUTH_HOME`, die Claude-Startdatei und die Codex-Datenbanken.
Die [Ausführung](betrieb.md#ausführung) beschreibt die Umgebung im Container.

## Referenzordner schreibgeschützt einbinden

`--mount-ro` stellt einen vorhandenen Ordner unter
`/references/<Ordnername>` zum Lesen bereit. Für mehrere Ordner wiederholst
du die Option.

```bash
./scripts/agent-container --mount-ro ../beispiel-repo run ls /references/beispiel-repo
```

Die [Details zu Referenzordnern](betrieb.md#referenzordner-schreibgeschützt-einbinden)
erklären die Pfadauflösung. Für weitere Repos mit Abhängigkeiten gibt es
[Mount-Dateien](betrieb.md#weitere-nachbar-repos-per---mount) mit dem
[Repo-Vertrag `x-ki-dev`](betrieb.md#repo-vertrag-x-ki-dev).

## Worktree-Modus (`--workdir`)

Mit `--workdir` arbeitet der Container am angegebenen Git-Worktree unter
demselben Pfad wie auf dem Host. ki-dev nutzt diesen Modus für Agenten und
Prüfbefehle, wenn das Profil `[container]` setzt. Der Ablauf legt Beads-
und Worktree-Rechte je Rolle fest. Bei `implement` darf `worker` im
Worktree schreiben, `review` darf lesen. Bei `investigate` lesen beide Rollen
den Worktree. Beide Abläufe geben beiden Rollen Beads-Lesezugriff. Das
Profil kann den Worktree-Zugriff weiter einschränken. Einzige Ausnahme von
der reinen Einschränkung ist `host`, nur ohne `[container]`
([Profil und Start](../../docs/ausfuehrer.de.md#profil-und-start)).

Die [Worktree-Mounts und Rollenrechte](betrieb.md#worktree-modus---workdir)
erklären den Schreibschutz und die flüchtige Beads-Lesekopie.

## Ablaufpakete (`KI_DEV_FLOW_PATH`)

`ki-dev -f NAME` findet externe Ablaufpakete über `KI_DEV_FLOW_PATH`.
Compose übernimmt den Wert vom Host aus `KI_DEV_AGENT_FLOW_PATH`. Der
Standardpfad im Container ist `/workspace/.local/ablaufpakete`. Mit einem
leeren Wert schaltest du die Suche über diese Variable ab.

Im Standardmodus liegt das Verzeichnis im schreibbar eingebundenen Repo.
Die Agent-UID entspricht der UID des Host-Benutzers, der das Image gebaut
hat. Gehört das Verzeichnis dieser UID, kann der Agent dort Dateien
anlegen und ändern. Dafür genügt der vorhandene Repo-Mount.

```bash
KI_DEV_AGENT_FLOW_PATH=/workspace/ablaufpakete ./scripts/agent-container shell
KI_DEV_AGENT_FLOW_PATH= ./scripts/agent-container shell  # ohne Suchpfad
```

## Dev- und Testmodus

Im Dev-Modus (Standard) bleiben Home und Linux-venv zwischen Starts erhalten.
Mit `--fresh` erhält der Start eigene temporäre Volumes. Beide Modi verwenden
dieselben Download-Caches und Host-Bind-Mounts.

```bash
./scripts/agent-container --fresh run ki-dev --help
```

Die [Volumes](betrieb.md#volumes-reset-und-prune) und deren
[Aufräumen](betrieb.md#reset-und-prune) stehen in der Betriebsanleitung.

## Betrieb und Konfiguration

- [Beads-Entwicklung unter `/beads`](betrieb.md#beads-entwicklung-unter-beads)
- [Container-Konfiguration](betrieb.md#container-konfiguration),
  [Auswertung und Priorität](betrieb.md#auswertung-und-priorität),
  [Zeitpunkt der Änderungen](betrieb.md#wann-änderungen-wirken) und
  [Reichweite gegenüber ki-dev](betrieb.md#reichweite-gegenüber-ki-dev)
- [Beads](betrieb.md#beads), [Beads-Journal](betrieb.md#beads-journal)
  und [direkter Dolt-Zugriff](betrieb.md#direkter-dolt-zugriff)
