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

The package module contains only functions; `[op.NAME] do = "FUNCTION"`
points to one of them. If the module has no `package_ops`, the
framework supplies the rest: the commands `start`, `resume`, `status`
and `history`, the run model, empty flow limits and the default reading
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

Next to a framework pattern (`pattern_catalog = ["ki_dev:review"]`),
the flow's `[vocabulary]` adds its own names to the pattern's
vocabulary (for example the state kind `machine` for an own state). A
name the pattern already defines is a load error.

`tests/test_flow_package_short_ops.py` runs the package
`tests/flow_packages/kurz` with the `mock` executor up to `finished`.
The module `kurz.py`:

```python
"""Paket kurz: eine eigene Operation zählt die Zeilen von notiz.txt."""


def count_lines(ctx):
    text = (ctx.workdir / "notiz.txt").read_text(encoding="utf-8")
    return {"event": "counted", "lines": len(text.splitlines())}
```

The flow `kurz.toml`:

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
operation = [{ do = "turn", template = "read", role = "reader" }]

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
