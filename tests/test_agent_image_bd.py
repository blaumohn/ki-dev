"""Der Agent baut bd aus dem gepinnten Beads-Quellstand."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_agent_image_builds_pinned_bd():
    dockerfile = (ROOT / "docker/agent/Dockerfile").read_text()
    assert "steveyegge" not in dockerfile
    assert "ARG BD_REPOSITORY" in dockerfile
    assert "ARG BD_COMMIT" in dockerfile
    after_arg = dockerfile.split("ARG BD_COMMIT\n", 1)[1]
    step = after_arg.split("\nRUN ", 1)[0]
    commands = [
        'git init --quiet',
        'git fetch --depth=1 "${BD_REPOSITORY}" "${BD_COMMIT}"',
        'git checkout --quiet --detach FETCH_HEAD',
        'test "$(git rev-parse HEAD)" = "$BD_COMMIT"',
        'build="$(printf \'%.7s\' "$BD_COMMIT")"',
        'CGO_ENABLED=1',
        'go build -tags gms_pure_go',
        '-X main.Build=${build} -X main.Commit=${BD_COMMIT}',
        '-o /usr/local/bin/bd ./cmd/bd',
    ]
    positions = [step.index(command) for command in commands]
    assert positions == sorted(positions)
    assert '&& test "$(git rev-parse HEAD)" = "$BD_COMMIT" \\' in step
    label = "LABEL ki-dev.bd-commit=${BD_COMMIT}"
    assert step.index(label) > positions[-1]


def test_local_beads_build_precedes_pinned_image_bd():
    dockerfile = (ROOT / "docker/agent/Dockerfile").read_text()
    image_path = re.search(r"\bPATH=(\S+)", dockerfile).group(1)
    beads = (ROOT / "compose.beads.yaml").read_text()
    beads_path = re.search(r"^\s+PATH: (\S+)$", beads, re.M).group(1)
    entries = image_path.split(":")
    assert entries[0] == "/opt/agent-bin"
    assert beads_path.split(":") == [
        entries[0],
        "/beads/.build/linux",
        *entries[1:],
    ]
