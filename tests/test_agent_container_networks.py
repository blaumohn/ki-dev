"""Docker-Netze: kein Projektnetz je Checkout; prune räumt Altnetze
auf."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from tests.test_agent_container import sandbox  # noqa: F401 (Fixture)

ROOT = Path(__file__).resolve().parents[1]

# Ergänzt den Fake-Docker der Sandbox um network ls/rm und ps --filter
# network=NAME; alle übrigen Aufrufe gehen an den ursprünglichen Fake.
NETWORK_DOCKER = """\
if [ "$1" = network ]; then
  echo "$*" >> "$FAKE_LOG/network-calls"
  case "$2" in
    ls) cat "$FAKE_LOG/networks" 2>/dev/null ;;
    rm) exit "$(cat "$FAKE_LOG/network-rm-exit" 2>/dev/null \\
      || echo 0)" ;;
  esac
  exit 0
fi
if [ "$1" = ps ]; then
  for arg; do
    case "$arg" in
      network=*)
        cat "$FAKE_LOG/net-${arg#network=}" 2>/dev/null
        exit 0 ;;
    esac
  done
fi
exec "$(dirname "$0")/docker-base" "$@"
"""

FOREIGN = "anderes-projekt_default"


@pytest.fixture
def box(sandbox):  # noqa: F811
    docker = sandbox.bin / "docker"
    docker.rename(sandbox.bin / "docker-base")
    sandbox.add_executable(docker, NETWORK_DOCKER)
    (sandbox.log / "networks").write_text(
        "bridge\nhost\n"
        "ki-dev-agent-111_default\n"
        "ki-dev-agent-222_default\n"
        f"{FOREIGN}\n"
        "ki-dev-agent-333_extra\n"
    )
    busy = sandbox.log / "net-ki-dev-agent-222_default"
    busy.write_text("lauf-1\n")
    return sandbox


@pytest.mark.parametrize(
    ("compose_file", "service"),
    [("compose.yaml", "agent"), ("compose.readme-check.yaml", "check")],
)
def test_containers_use_the_default_bridge(compose_file, service):
    compose = yaml.safe_load((ROOT / compose_file).read_text())
    assert compose["services"][service]["network_mode"] == "bridge"
    assert "networks" not in compose


def test_prune_removes_only_unused_agent_networks(box):
    _, stdout, _ = box.run("prune", "--yes")
    assert box.logged("network-calls")[-1] == (
        "network rm ki-dev-agent-111_default"
    )
    assert "  ki-dev-agent-111_default\n" in stdout
    assert "ki-dev-agent-222_default (Container: lauf-1)" in stdout
    assert FOREIGN not in stdout
    assert "ki-dev-agent-333_extra" not in stdout
    assert stdout.endswith("Keine verwaisten Agent-Volumes.\n")


def test_prune_without_terminal_keeps_networks_but_lists_volumes(box):
    _, stdout, stderr = box.run("prune", retcode=1)
    assert "ki-dev-agent-111_default" in stdout
    assert "Netze nicht entfernt" in stderr
    assert "Keine verwaisten Agent-Volumes." in stdout
    assert box.logged("network-calls") == [
        "network ls --format {{.Name}}"
    ]


def test_prune_reports_failed_network_removal(box):
    (box.log / "network-rm-exit").write_text("1")
    _, stdout, stderr = box.run("prune", "-y", retcode=1)
    assert "Netze nicht entfernt; siehe Docker-Meldung" in stderr
    assert "Keine verwaisten Agent-Volumes." in stdout


def test_prune_without_agent_networks_is_silent(box):
    (box.log / "networks").write_text(f"bridge\n{FOREIGN}\n")
    _, stdout, _ = box.run("prune", "--yes")
    assert stdout == "Keine verwaisten Agent-Volumes.\n"
    assert box.logged("network-calls") == [
        "network ls --format {{.Name}}"
    ]
