[Deutsch](README.md) · English

# Example flows

**Framework and package:** the framework is [`src/ki_dev`](../src/ki_dev/),
the packages live here. Each folder holds one package with its flow file,
its own templates and, where needed, its own Python. The framework runs
the flow and provides shared patterns, operations and texts.

| Package | Content |
|---|---|
| [`kurz`](kurz/) | counts the lines of a file and hands off to an agent |
| [`implement_recheck`](implement_recheck/) | write, review, recompute before integration |
| [`schichten`](schichten/) | write and review with its own review questions, then integration |
| [`reihe`](reihe/) | one assignment across many input files: a fresh session per input, a sample is reviewed before merging ([One assignment across many packages](../docs/ablaufpakete.en.md#one-assignment-across-many-packages-with-ki_devreihe)) |
| [`umgebung`](umgebung/) | runs a tool in the interpreter of the package `.venv` ([Operation with its own environment](../docs/ablaufpakete.en.md#operation-with-its-own-environment)) |

**Usage:** `KI_DEV_FLOW_PATH` names the package folder, `-f` the flow.
In the ki-dev checkout, this command loads the flow and shows the help
for its commands; a run begins with `start`:

```sh
KI_DEV_FLOW_PATH="$PWD/workflows/kurz" ki-dev -f kurz --help
```

**Own op:** [`kurz`](kurz/) is the clearest example. In
[`kurz.toml`](kurz/kurz.toml), `do = "count_lines"` binds the function
of the same name in [`kurz.py`](kurz/kurz.py). For a complete run, see
[First run of your own](../docs/ablaufpakete.en.md#first-run-of-your-own).
