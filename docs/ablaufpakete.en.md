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
