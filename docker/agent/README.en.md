[Deutsch](README.md) · English

# Agents in the Docker container

The agent container runs Codex and Claude Code in their own Linux
environment. `scripts/agent-container` builds the image and starts it
with Docker Compose. In the default mode the checkout is mounted
writable at `/workspace`. You can try ki-dev there or run the tests.

The operations guide [betrieb.md](betrieb.md) is available in German
only; the links below name the section.

## Known limits

**Agent starts agent.** The execution policy sets defaults when a CLI
starts. The CLIs' own sandboxes are disabled for use in the container.
The policy is readable by processes in the container and contains no
secrets.

| Caller | How the call comes about |
| --- | --- |
| ki-dev | The executor builds the call with fixed arguments. |
| Human | You choose what is started with `run` or `shell`. |
| Agent in the container | A running agent can start another CLI process, for example Claude from Codex. Both have the same access to credentials and network. |

For foreign checkouts and prompts with unknown content you can use the
[example with scripted answers](../../docs/vertiefung.en.md#demo-without-model-access).
It needs no model access. Further isolation is not implemented yet: the
CLI sandbox inside the container and Docker Sandboxes with separate
credential and network access.

The sign-in directories are writable too. If needed, use separate
directories for the container via `KI_DEV_AGENT_AUTH_HOME`, so that an
agent does not write changes into your host configuration.

## Requirements on the host

- Docker with a running daemon, Compose and Buildx. The image build
  downloads base images and tools from the network.
- Git and Python 3 with `jsonschema`, plus `plumbum` for `--mount`.
  The launcher uses `.venv/bin/python` if present, otherwise `python3`.
- The host directories `.claude`, `.codex` and `.gemini` in the home
  directory or under `KI_DEV_AGENT_AUTH_HOME`. An empty directory is
  enough for CLIs you do not use.
- Optional: a Beads checkout next to `ki-dev` or under
  `KI_DEV_AGENT_BEADS_REPO`. The required `bd` ships with the image
  built by `./scripts/agent-container build`. A local Linux build is
  needed only for an image whose `ki-dev.bd-commit` label does not
  match the pinned revision.

Run `scripts/agent-container` in the cloned repository on the host.
Inside the container (`KI_DEV_AGENT_CONTAINER=1`) the script stops
before the Docker call with a hint. Run the desired command directly
there, for example `bd prime` or `python -m pytest`.

## Build the image and bd

1. Build the image in the ki-dev checkout. `image` shows the tag used
   by `run` and `shell`.

   ```bash
   ./scripts/agent-container build
   ./scripts/agent-container image
   ```

2. Only for an older image without a matching label: if the Beads
   checkout has no `.build/linux/bd` yet, build it with the image. The
   [first Linux build of bd](betrieb.md#erster-linux-build-von-bd)
   shows the command and how the source revision is chosen.

The image contains ki-dev, Codex, Claude Code, `bd` and `dolt`. The
[image details](betrieb.md#image-und-build-caches) explain versions,
build context and caches.

## Sign-in and start

Sign in on the host with the agent CLI you want to use. The container
mounts all three sign-in directories writable under `/home/agent`.
File-based sign-ins can be reused there and tokens refreshed. If the
sign-in exists only in the macOS keychain, sign in again inside the
container.

Check the start with `ki-dev --help` or open a Bash in `/workspace`.

```bash
./scripts/agent-container run ki-dev --help
./scripts/agent-container shell
```

`run codex login status` or `run claude auth status` after
`./scripts/agent-container` checks the respective sign-in. The
[section on credentials](betrieb.md#anmeldedaten-im-container) explains
`KI_DEV_AGENT_AUTH_HOME`, the Claude start file and the Codex
databases. [Execution](betrieb.md#ausführung) describes the environment
in the container.

## Mount reference directories read-only

`--mount-ro` provides an existing directory for reading under
`/references/<directory name>`. Repeat the option for several
directories.

```bash
./scripts/agent-container --mount-ro ../example-repo run ls /references/example-repo
```

The [details on reference directories](betrieb.md#referenzordner-schreibgeschützt-einbinden)
explain path resolution. For further repos with dependencies there are
[mount files](betrieb.md#weitere-nachbar-repos-per---mount) with the
[repo contract `x-ki-dev`](betrieb.md#repo-vertrag-x-ki-dev).

## Worktree mode (`--workdir`)

With `--workdir` the container works on the given Git worktree under
the same path as on the host. ki-dev uses this mode for agents and
check commands when the profile sets `[container]`. The flow defines
Beads and worktree permissions per role. In `implement`, `worker` may
write in the worktree and `review` may read. In `investigate` both
roles read the worktree. Both flows give both roles read access to
Beads. The profile can restrict worktree access further. The only
exception to pure restriction is `host`, allowed only without `[container]`
([profile and start, German](../../docs/ausfuehrer.de.md#profil-und-start)).

The [worktree mounts and role permissions](betrieb.md#worktree-modus---workdir)
explain the write protection and the temporary read copy of Beads.

## Flow packages (`KI_DEV_FLOW_PATH`)

`ki-dev -f NAME` finds external flow packages via `KI_DEV_FLOW_PATH`.
Compose takes the value from `KI_DEV_AGENT_FLOW_PATH` on the host. The
default path in the container is `/workspace/.local/ablaufpakete`. An
empty value switches off the search via this variable.

In the default mode the directory lies in the writable repo mount. The
agent UID equals the UID of the host user who built the image. If the
directory belongs to this UID, the agent can create and change files
there. The existing repo mount is enough for that.

```bash
KI_DEV_AGENT_FLOW_PATH=/workspace/ablaufpakete ./scripts/agent-container shell
KI_DEV_AGENT_FLOW_PATH= ./scripts/agent-container shell  # no search path
```

## Dev and test mode

In dev mode (the default) home and the Linux venv persist between
starts. With `--fresh` the start gets its own temporary volumes. Both
modes use the same download caches and host bind mounts.

```bash
./scripts/agent-container --fresh run ki-dev --help
```

[Volumes](betrieb.md#volumes-reset-und-prune) and
[cleaning them up](betrieb.md#reset-und-prune) are in the operations
guide.

## Operation and configuration

- [Beads development under `/beads`](betrieb.md#beads-entwicklung-unter-beads)
- [Container configuration](betrieb.md#container-konfiguration),
  [evaluation and priority](betrieb.md#auswertung-und-priorität),
  [when changes take effect](betrieb.md#wann-änderungen-wirken) and
  [reach relative to ki-dev](betrieb.md#reichweite-gegenüber-ki-dev)
- [Beads](betrieb.md#beads), [Beads journal](betrieb.md#beads-journal)
  and [direct Dolt access](betrieb.md#direkter-dolt-zugriff)
