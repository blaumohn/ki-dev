---
layout: page
title: Flow package with its own operation
permalink: /en/ablaufpakete/
---

[Deutsch](ablaufpakete.de.md)

# Flow package with its own operation

The full description of bindings, the ops catalogue and shared patterns
is available in German only. This page covers a package with its own
operation in a few lines.

The package module contains functions and can define `PLUG`.
`[op.NAME] do = "FUNCTION"` binds one of these functions as an operation.

If the package module has no `package_ops`, the framework supplies the
commands `start`, `resume`, `status` and `history`, the run model, empty
flow limits and the default reading
of an answer (a JSON object with `event`, an event leaving the state).
A package that supplies `package_ops(flow)` itself keeps working as
before.

The function receives a context with `workdir` (working directory of
the run) and `inputs` (the inputs of its binding by name). It returns
the name of an event or an object with `event` and further run data.
A `do` without a dot names a function of the module; a `do` with a dot
names a catalogue operation of the pattern catalogue (for example
`checks.preflight`). A missing function is a load error naming the
package path and the name.

`params` in `[op.NAME]` declares default values for a package function.
Only bindings of package functions accept this field. A catalogue
binding with `params` causes a load error naming the flow and operation.
The function reads the effective values through `ctx.params`. With no
defaults, the mapping is empty.

```toml
[op.score]
do = "score"
input = []
output = "score"
events = ["scored"]
params = { threshold = 0.80, sample_size = 50 }
```

The profile can override individual defaults for the run:

```toml
[params.score]
threshold = 0.87
```

The function receives `threshold = 0.87` and `sample_size = 50`.
Defaults can be strings, numbers, or booleans. Each override must match
the default's type. An integer is also accepted for a floating-point
default. An unknown operation, a missing default, or an incompatible
type produces a profile error before the run, naming the operation and
key. `status` shows the profile values by operation under `params`.
Catalogue operations receive their declared inputs through `input`.

Next to a framework pattern (`pattern_catalog = ["ki_dev:review"]`),
the flow's `[vocabulary]` adds its own names to the pattern's
vocabulary (for example the state kind `machine` for an own state). A
name the pattern already defines is a load error.

### Turn response fields as run data

Under the default package contract, a turn without `answer_schema`
accepts only `event`. Set `answer_schema` on the turn state in the
flow TOML to declare more fields using JSON Schema (Draft 2020-12).
The outgoing transitions determine the allowed values of the required
`event` field. The schema must allow each additional field.

```toml
[op.save]
do = "save"
input = ["summary", "count"]
output = "saved"
success = "done"
params = { prefix = "Result" }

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

In a flow with `[statechart]`, use `[state.read.answer_schema]` for
the same declaration. If the `answered` transition leads to the state
with the `save` operation, the response
`{"event":"answered","summary":"Three findings","count":3}` supplies
`summary` and `count` as run data. The binding passes them through
`ctx.inputs`. The effective binding parameters are in `ctx.params`.

```python
def save(ctx):
    return {
        "summary": ctx.inputs["summary"],
        "count": ctx.inputs["count"],
        "prefix": ctx.params["prefix"],
    }
```

If a required field is missing or has the wrong type, the next
invocation includes a protocol error naming the field path. After
`protocol_attempts` failed attempts, the run stops in the turn state.

## First run of your own

The package [`workflows/kurz`](../workflows/kurz/)
counts the lines in `notiz.txt` in the working directory. It contains
these files.

```text
kurz/
  kurz.py
  kurz.toml
  templates/
    kurz/
      read.txt
```

The module `kurz.py` counts the lines and returns the count with the
`counted` event. `PLUG` exposes the count to the template as `lines`.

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

The flow `kurz.toml` starts the operation. `read` takes its result as input
and hands off to `reader`.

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

The template `templates/kurz/read.txt` inserts the task ID and line count
and shows the expected reply.

```text
Auftrag ${bead}

notiz.txt hat ${lines} Zeilen.

Antwort: {"event": "done"}
```

Start in the ki-dev checkout with `ki-dev`, `git` and `bd` on your `PATH`.
Create a temporary Git working directory with an initial commit and
`notiz.txt`, then create the task there as a bead.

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

Save the profile next to the working directory. The `.` paths are
relative to the invocation from `work/`. The `mock` executor returns
the fixed reply `done`. The profile requires the `[finalization]` table.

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

Start the run from the working directory in the same shell.
`KI_DEV_FLOW_PATH` points to the package directory and `--profile` to the
run profile.

```sh
KI_DEV_FLOW_PATH="$package_dir" ki-dev -f kurz start "$bead" \
  --profile ../mock.toml --runs-dir ../runs --run-id kurz
```

The output reports `"status": "finished"` and `"state": "finished"`.
The saved handoff to `reader` contains `notiz.txt hat 3 Zeilen.`

```console
$ cat ../runs/kurz/handoffs/turns/*-reader.md
```

If `notiz.txt` is missing, the run stops at `count` and reports the
missing file.

## A fresh session per call

The turn operation accepts the optional field `session = "fresh"`:

```toml
operation = [{ do = "turn", template = "read", role = "reader", session = "fresh" }]
```

Every call of this state then starts a new session of the role, and
`max_context_tokens` applies to that session only. Retries and `resume`
of the same call continue its session. Without the field, a role keeps
one session per run. Any other value is a load error.

## One assignment across many packages with `ki_dev:reihe`

The [example package `workflows/reihe`](../workflows/reihe/) uses
the `reihe` pattern and provides templates for the worker and the
human decision. In the working directory, create `auftrag.md` with
the shared assignment and inputs such as `packages/a.json`. Start
the workflow with a bead from that directory.

```sh
ki-dev -f /path/to/reihe/reihe.toml start BEAD --profile profile.toml
```

The selection operation sorts the matching input paths. The read-only
`worker` role receives the assignment and one input file per fresh
session. It returns the result in `answer`, for example
`{"event":"submitted","answer":{"name":"Example"}}`.

The `[op.pruefen]` binding calls a package function with `package`
(the relative input path) and `answer` (the payload). The function
receives its effective operation parameters in `ctx.params`. It
returns `passed` or an object with `event = "rejected"` and a
nonblank message in `meldung`. The example checks that `answer.name`
contains text.

Also use the `[op.take]`, `[op.publish]`, `[op.sample]`,
`[op.discard]`, and `[op.merge]` bindings from the
[example workflow](../workflows/reihe/reihe.toml). The package's ops
module imports the supplied `take` and `sample` functions and the
`PLUG` context plug. `publish`, `discard`, and `merge` call the catalog
operations `series.publish`, `series.discard`, and `series.merge`. The `usage_group = ["package"]` projection in
`[op.take].output` associates calls in the run history with their input
paths. For existing bindings of the supplied `take` function, add the
`inline_chars` default to `params` and include both text fields in
`output` when needed.

The run profile can set the input glob, the assignment path, the
attempt limit, and the character limit per file under `[params.take]`.
It sets the sample size `n` under `[params.sample]`. These are the
example defaults. The profile assigns executors to `worker` and `review`.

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

After a rejection, the next fresh session receives the check message.
When attempts run out, the run pauses with the package path and the
message. Use `resume RUN --answer '{"event":"skip"}'` to move to the
next package. Use `{"event":"retry"}` to reset the attempt count for
the current package.

The workflow publishes accepted answers atomically under
`results/accepted/<input-path>.json`. Package selection skips inputs
with an existing result file. `results/summary.json` contains the
answers and skipped packages with their messages. `history RUN`
reports the sum of fresh tokens across all calls for each package.

After the last package, `sample` randomly draws `n` pairs of package
and published result and stores them under `sample` in the run data.
If the series has fewer results than `n`, the review reads all of
them; without any result, the run merges without a review. The
`review` role reads the pairs in a fresh session, without a diff. It
answers `{"event":"PASS"}` to merge. A rejection names a reason for
each drawn package, for example
`{"event":"rejected","findings":[{"package":"packages/b.json","reason":"name missing"}]}`.
The run then pauses with the pairs and reasons. With
`{"event":"correct"}`, it discards only the named results, recomputes
those packages in fresh sessions, and draws a new sample. With
`{"event":"accept"}`, it merges anyway and records the rejection under
`accepted_sample_rejection` in the run data and in
`results/summary.json`.
For long runs, increase `max_steps` and `max_agent_calls` under
`[limits]`.
The work of a series can also be done by a local model
([`openai-http` executor](#local-model-openai-http)). For executors
without file access, insert `${package_text}` and `${assignment_text}`
in the worker template. `take` reads both files as UTF-8 and the
example binding copies the texts into the run data. If either file
exceeds `inline_chars`, `take` fails with the file path and limit.
For longer prompts, set `[tool.ki-dev.handoff].base_max_chars` in the
working directory's `pyproject.toml` to fit the entire base handoff
(default 5000 characters).

## Handoff context blocks

Shared context blocks in `ops/context/blocks.py` include `criteria`,
`guidelines`, `next_steps`, and `checks`. The `checks` block lists the run's
preflight checks with their source, command, stage, and time limit.

### Own fields and blocks of a package

A package adds its own fields and blocks with `PLUG` in its ops module:
`Plug(FIELDS, {**BLOCKS, **own})`. Without `PLUG`, or without an ops
module, the framework's plug applies. Loading fails with the flow and
block name if a declared block is in neither. Fields and blocks receive
`turn` ([`TurnInput`](../src/ki_dev/ops/context/turn_input.py)); `turn.data`
holds the run data at the handoff, such as validated fields from an
earlier turn response or fields a package op stores via its `output`
binding. Here `collect_quotes` returns the quotes
(`output = { quotes = ["quotes"] }`), and the next state declares
`context = [{ use = "quotes" }]` and uses `${count}` in its template:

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

## Operation with its own environment

Ops run in the ki-dev interpreter: [`_import_local`](../src/ki_dev/flow/package.py)
loads the package module into the ki-dev process. There an op relies
only on the standard library and ki-dev with its dependencies, such as
Plumbum for processes. Heavy dependencies like torch or scikit-learn
belong in a `.venv` of the package. The op starts that interpreter as a
subprocess with an argument list, without a shell. Input and output are
files in the working directory, and the exit status yields the event.

The package [`workflows/umgebung`](../workflows/umgebung/) shows the
pattern. The op in `umgebung.py` runs `tool.py` with the interpreter at
`.venv/bin/python` next to the module. `tool.py` reads `input.txt` and
writes `output.txt` into the working directory. Exit 0 yields
`produced`, any other exit status `failed`; the flow `umgebung.toml`
has a transition for both events. If the interpreter is missing or the
tool exceeds the time limit, the op ends with an error instead of an
event.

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

The package sets up the `.venv`; ki-dev does not create it. In the
package directory, `python -m venv .venv` and
`.venv/bin/pip install PACKAGES` are enough. The package's `.gitignore`
excludes `.venv/`.

## Running a check with `checks.recheck`

A package function never runs agent code inside the ki-dev process. To
recheck that code, the package binds the catalogue operation instead. A
package with its own function module loads it through
`pattern_catalog = ["ki_dev:review"]`. The example below assumes a
package that already loads this catalogue. Add `recheck` to
`[vocabulary].operations`, `ok` and `wrong` to `[vocabulary].events`,
and `machine` to `[vocabulary].kinds`. The binding and a state that calls
it are:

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

Exit status 0 produces `ok` and an empty `wrong` list. Any other exit
status produces `wrong` with at most 20 sanitized stdout lines; a start
failure, timeout or input read error also produces `wrong` with a diagnostic.
The flow needs a transition for each event.

The command belongs in the run profile, for example:

```toml
[recheck]
argv = ["python", "-"]
timeout_s = 60
stdin_file = "../check.py"
```

`argv` is a nonempty list of nonblank arguments. `timeout_s` is optional,
must be positive and defaults to 360 seconds. `stdin_file` is optional;
without it stdin is empty. Its path must be relative to the working
directory and outside it; the file must contain readable UTF-8. An invalid
table is a profile error. If the flow uses `checks.recheck` without
`[recheck]`, `start` stops at the first handoff; `resume` does not run
this handoff check. If the run reaches the operation before any handoff,
the operation returns the `wrong` event when the table is missing.

The file is hidden from the implementer only with `[container]`: the check
protects the working directory, the shared Git directory and the directories
in `[container].references`, including through symlinks. ki-dev does not
know or protect other launcher mounts, such as `/beads`.

## Executors

The profile assigns an executor to each role by name; the names, their
transports and the measurements they require are declared in
[`executors.toml`](../src/ki_dev/adapter/executors.toml).

### Local model: `openai-http`

The `openai-http` executor sends a turn to a model through the
OpenAI-compatible `/v1/chat/completions` interface offered by the
llama.cpp server, Ollama, and MLX. Where the server runs (container or
native) is outside ki-dev; conversation content stays on the server's
machine.

```toml
[worker]
executor = "openai-http"
base_url = "http://127.0.0.1:8080/v1"   # llama.cpp server in Docker
model = "qwen2.5-7b-instruct"
timeout_s = 300       # optional, default 180
max_tokens = 1024     # optional, otherwise the server's limit
temperature = 0       # optional, default 0
```

- **One call per handoff:** The rendered prompt is the only message,
  without a session. If the state has an `answer_schema`, it is sent as
  `response_format` (`json_schema`). The answer goes through the same
  answer check as with the other executors.
- **No tools, no file access:** The executor only suits turns whose
  result is in the answer fields, such as the work in `ki_dev:reihe`.
  Put everything the model needs in the prompt. In `ki_dev:reihe`,
  insert `${package_text}` and `${assignment_text}` in the worker
  template to include the input and assignment. Access rights, the
  working directory, and the container do not apply to this role.
- **Usage:** Tokens from the response's `usage` appear in the run's
  usage totals at a cost of 0. The provider family is `local`; there is
  no quota check.
- **Errors:** If the server is unreachable, returns an HTTP error,
  times out, drops the connection, or the response body is not valid
  JSON in the form of a chat completion (`choices`, `usage`), the call
  ends with an error result and a reason, and the run pauses. Except
  for an unreachable server, the usage is then unknown; as with the
  other executors, no further call starts without reconciliation.
- **Answer text outside the schema:** If the model's text does not
  satisfy the `answer_schema`, the call succeeded and is booked; the
  answer check reports a protocol error, and the next attempt receives
  its message.

See the [executor section (German)](ausfuehrer-schutz.de.md#lokales-modell-openai-http).
