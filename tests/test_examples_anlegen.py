import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
import yaml

from ki_dev.adapter.executors import ClaudeCliAdapter
from ki_dev.cli import main
from ki_dev.runner import container
from ki_dev.tool_versions import load_tool_versions
from tests.bead_field_limits import (
    check_field_limits,
    path_without_pyyaml,
)
from tests.executors.usage_fakes import claude_result_event

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "examples/anlegen.sh"


SOURCES = {
    ("schichten",): (
        "schichten/profil.toml", "schichten/vorgang.toml",
    ),
    ("abstimmung",): (
        "abstimmung/profil.toml", "abstimmung/vorgang.toml",
    ),
    ("rounding", "clean"): (
        "rounding/profile.toml", "rounding/tasks/clean.toml",
    ),
    ("rounding", "contradiction"): (
        "rounding/profile.toml", "rounding/tasks/contradiction.toml",
    ),
}


def anlegen(tmp_path: Path, args: tuple[str, ...], *, relative=False):
    result = subprocess.run(
        [
            "bash", "-e", "-c",
            'unset KI_DEV_FLOW_PATH; eval "$(\"$@\")"; '
            'printf "%s\\n" "$PWD" "$BEAD" "$KI_DEV" '
            '"$KI_DEV_FLOW_PATH"; '
            'bash -c \'printf "%s\\n" "$KI_DEV_FLOW_PATH"\'',
            "bash", str(SCRIPT), *args,
        ],
        cwd=tmp_path if relative else ROOT,
        env={
            **os.environ,
            "KI_DEV_BEISPIELE": (
                "beispiele" if relative else str(tmp_path / "beispiele")
            ),
            "HOME": str(tmp_path / "home"),
            "XDG_CONFIG_HOME": str(tmp_path / "home/.config"),
            "PATH": path_without_pyyaml(tmp_path / "shim"),
        },
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.splitlines()


def test_anlegen_installs_bead_field_limits(tmp_path):
    work, *_ = anlegen(tmp_path, ("schichten",))
    check_field_limits(Path(work), tmp_path / "home")


@pytest.mark.parametrize(("text", "missing"), [
    ("export.auto: false\n", "Kein lint:-Block"),
    ("lint:\n  x: 1\n", "Kein Eintrag max-chars unter validation:"),
])
def test_missing_lint_block_stops_before_bead(tmp_path, text, missing):
    clone = tmp_path / "klon"
    shutil.copytree(ROOT / "examples", clone / "examples")
    (clone / ".beads").mkdir()
    (clone / ".beads/config.yaml").write_text(text)
    basis = tmp_path / "beispiele"
    result = subprocess.run(
        [str(clone / "examples/anlegen.sh"), "schichten"],
        env={**os.environ, "KI_DEV_BEISPIELE": str(basis),
             "HOME": str(tmp_path / "home")},
        capture_output=True, text=True, check=False,
    )
    assert result.returncode != 0 and result.stdout == ""
    last = result.stderr.splitlines()[-1]
    assert last == f"{missing} in {clone}/.beads/config.yaml."
    assert list(basis.glob("*/app/.beads/config.yaml"))
    assert not list(basis.glob("*/app/.beads/metadata.json"))


@pytest.mark.parametrize("args", list(SOURCES), ids="-".join)
def test_anlegen(tmp_path: Path, args: tuple[str, ...]):
    example = args[0]
    profile_file, task_file = (
        ROOT / "examples" / name for name in SOURCES[args]
    )
    result = anlegen(tmp_path, args)
    work, bead, clone, flow_path, child_flow_path = result
    worktree = Path(work)
    assert worktree.parent.parent == tmp_path / "beispiele"
    assert clone == str(ROOT)
    assert flow_path == ":".join(
        str(ROOT / "workflows" / name)
        for name in ("schichten", "implement_recheck")
    )
    assert child_flow_path == flow_path
    profile = worktree / ".ki-dev/profiles/default.toml"
    assert profile.read_bytes() == profile_file.read_bytes()
    branches = subprocess.run(
        ["git", "branch", "--format=%(refname:short)"],
        cwd=worktree, capture_output=True, text=True, check=True,
    )
    assert set(branches.stdout.splitlines()) == {"main", "work"}
    assert subprocess.run(
        ["git", "branch", "--show-current"],
        cwd=worktree, capture_output=True, text=True, check=True,
    ).stdout.strip() == "work"
    for source in (ROOT / "examples" / example / "repo").iterdir():
        if source.is_file():
            assert (worktree / source.name).read_bytes() == (
                source.read_bytes()
            )
    shown = subprocess.run(
        ["bd", "show", bead, "--json"],
        cwd=worktree, capture_output=True, text=True, check=True,
    )
    issue = json.loads(shown.stdout)[0]
    with task_file.open("rb") as file:
        expected = tomllib.load(file)
    for field in ("title", "description", "design"):
        assert issue[field] == expected[field].strip()
    assert issue["acceptance_criteria"] == (
        expected["acceptance"].strip()
    )
    if example == "schichten":
        assert len(issue["acceptance_criteria"].splitlines()) == 10
    if example == "rounding":
        assert (worktree / "test_rounding.py").read_text("utf-8") == (
            expected["test"].strip() + "\n"
        )
        assert subprocess.run(
            ["git", "ls-files", "test_rounding.py"], cwd=worktree,
            capture_output=True, text=True, check=True,
        ).stdout.strip() == "test_rounding.py"


@pytest.mark.parametrize(
    "relative", [False, True], ids=["absolut", "relativ"],
)
def test_rounding_cases_are_copied_beside_app(tmp_path, relative):
    work, *_ = anlegen(
        tmp_path, ("rounding", "clean"), relative=relative,
    )
    worktree = Path(work).resolve()
    assert worktree.parent.parent == (tmp_path / "beispiele").resolve()
    rounding_recheck_script(worktree)


def rounding_recheck_script(worktree):
    profile = worktree / ".ki-dev/profiles/default.toml"
    config = tomllib.loads(profile.read_text(encoding="utf-8"))
    assert "container" in config
    recheck = config["recheck"]
    assert recheck["argv"] == ["python3", "-"]
    script = (worktree / recheck["stdin_file"]).resolve()
    original = ROOT / "examples/rounding/recheck_cases.py"
    assert script == worktree.parent / "recheck_cases.py"
    assert script.read_bytes() == original.read_bytes()
    assert not list(worktree.rglob(script.name))
    return script


def test_rounding_cases_are_outside_worker_mounts(
    tmp_path, launcher_trace, monkeypatch, capsys,
):
    result = anlegen(tmp_path, ("rounding", "clean"))
    work, bead, _, flow_path, _ = result
    worktree = Path(work).resolve()
    script = rounding_recheck_script(worktree)
    original = ROOT / "examples/rounding/recheck_cases.py"

    monkeypatch.chdir(worktree)
    monkeypatch.setenv("KI_DEV_FLOW_PATH", flow_path)
    with pytest.raises(SystemExit) as raised:
        main([
            "-f", "implement_recheck", "start", bead,
            "--runs-dir", str(tmp_path / "runs"),
        ])
    out, err = capsys.readouterr()
    assert raised.value.code == 0, (out, err)
    assert json.loads(out)["state"] == "implement.blocked", (out, err)

    args, env = json.loads(launcher_trace.read_text(encoding="utf-8"))
    mounts = effective_bind_sources(args, env)
    assert worktree in mounts
    for cases in (script, original):
        visible = [
            mount for mount in mounts if cases.is_relative_to(mount)
        ]
        assert not visible, (cases, visible)


@pytest.fixture
def launcher_trace(tmp_path, monkeypatch):
    """Ersetzt Docker am Prozessrand und hält den Umsetzer-Turn fest."""
    home = tmp_path / "agent-auth"
    for name in (".claude", ".codex", ".gemini"):
        (home / name).mkdir(parents=True)
    binary = tmp_path / "docker"
    trace = tmp_path / "worker.json"
    version = ClaudeCliAdapter().cli_version_pin
    bd_commit = load_tool_versions()["BD_COMMIT"]
    answer = json.dumps({"event": "blocked", "feedback": "Testhalt"})
    line = json.dumps(claude_result_event(
        result=answer, num_turns=1, total_cost_usd=0.01,
        session_id="019a0000-0000-7000-8000-000000000001",
        usage={
            "input_tokens": 10, "output_tokens": 5,
            "cache_read_input_tokens": 0,
            "cache_creation_input_tokens": 0,
        },
    ))
    binary.write_text(f"""#!{sys.executable}
import json
import os
import sys
from pathlib import Path

args = sys.argv[1:]
if args[:2] == ["image", "inspect"]:
    print("{bd_commit}")
    sys.exit(0)
command = args[args.index("agent") + 5:]
if command[:2] == ["test", "-f"]:
    sys.exit(not Path(command[2]).is_file())
if command == ["claude", "--version"]:
    print("{version} (Claude Code)")
elif command[:1] == ["claude"]:
    env = {{name: os.environ[name] for name in (
        "HOME", "KI_DEV_AGENT_REPO", "KI_DEV_AGENT_CACHE_DIR",
        "KI_DEV_AGENT_AUTH_HOME", "KI_DEV_AGENT_BEADS_REPO",
        "KI_DEV_CLAUDE_STATE",
    ) if name in os.environ}}
    Path({str(trace)!r}).write_text(json.dumps([args, env]))
    print({line!r})
else:
    sys.exit("Unerwarteter Docker-Aufruf")
""", encoding="utf-8")
    binary.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=os.pathsep)
    monkeypatch.setenv("KI_DEV_AGENT_AUTH_HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("KI_DEV_AGENT_CONTAINER", "0")
    monkeypatch.setenv("KI_DEV_AGENT_BEADS_REPO", "")
    monkeypatch.setattr(
        container, "default_launcher",
        lambda: ROOT / "scripts/agent-container",
    )
    return trace


COMPOSE_VARIABLE = re.compile(r"\$\{(\w+)(?::([-?])([^{}$]*))?\}")


def compose_mount_source(value, env):
    while "$" in value:
        match = COMPOSE_VARIABLE.search(value)
        assert match is not None, value
        name, operator, default = match.groups()
        resolved = env.get(name)
        if not resolved:
            assert operator == "-", name
            resolved = default
        value = value[:match.start()] + resolved + value[match.end():]
    return value


def effective_bind_sources(args, env):
    """Lange Compose-Volume-Einträge nach Ziel zusammenführen."""
    split = args.index("run")
    options = args[:split]
    files = [
        Path(options[index + 1])
        for index, arg in enumerate(options) if arg == "-f"
    ]
    base = files[0].parent
    mounts = {}
    for path in files:
        config = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert "include" not in config
        agent = config["services"]["agent"]
        assert {"extends", "volumes_from"}.isdisjoint(agent)
        for volume in config.get("volumes", {}).values():
            assert {"driver", "driver_opts", "external"}.isdisjoint(
                volume or {}
            )
        for mount in agent.get("volumes", []):
            assert mount["type"] in {"bind", "tmpfs", "volume"}, mount
            mounts[mount["target"]] = (
                base / compose_mount_source(mount["source"], env)
                if mount["type"] == "bind" else None
            )
    run = args[split + 1:args.index("agent", split)]
    for index, arg in enumerate(run):
        if arg in {"-v", "--volume"}:
            source, target, *_ = run[index + 1].split(":")
            mounts[target] = Path(source)
    return {source.resolve() for source in mounts.values() if source}


def test_default_location_uses_home(tmp_path: Path):
    beads = tmp_path / "home/.beads"
    beads.mkdir(parents=True)
    (beads / "machine-id").write_text("machine\n")
    env = {
        **os.environ,
        "HOME": str(tmp_path / "home"),
        "XDG_CONFIG_HOME": str(tmp_path / "home/.config"),
        "TMPDIR": str(ROOT),
    }
    env.pop("KI_DEV_BEISPIELE", None)
    env.pop("XDG_CACHE_HOME", None)
    result = subprocess.run(
        [str(SCRIPT), "schichten"], cwd=ROOT, env=env,
        capture_output=True, text=True, check=True,
    )
    work, bead = subprocess.run(
        ["bash", "-c",
         result.stdout + '\nprintf "%s\\n" "$PWD" "$BEAD"'],
        capture_output=True, text=True, check=True,
    ).stdout.splitlines()
    assert Path(work).parent.parent == (
        tmp_path / "home/.cache/ki-dev/beispiele"
    )
    assert (Path(work).parent / "app/.git").is_dir()
    subprocess.run(
        ["bd", "show", bead], cwd=work, env=env,
        capture_output=True, text=True, check=True,
    )


@pytest.mark.parametrize("marker", ["config.yaml", "metadata.json"])
def test_beads_ancestor_is_rejected_without_changes(
    tmp_path: Path, marker: str,
):
    beads = tmp_path / ".beads"
    beads.mkdir()
    config = beads / marker
    config.write_bytes(b"existing: configuration\n")
    basis = tmp_path / "new" / "beispiele"
    result = subprocess.run(
        [str(SCRIPT), "schichten"], cwd=ROOT,
        env={**os.environ, "KI_DEV_BEISPIELE": str(basis),
             "HOME": str(tmp_path / "home")},
        capture_output=True, text=True, check=False,
    )
    assert result.returncode != 0
    assert result.stdout == ""
    assert len(result.stderr.splitlines()) == 1
    assert str(tmp_path) in result.stderr
    assert "KI_DEV_BEISPIELE" in result.stderr
    assert config.read_bytes() == b"existing: configuration\n"
    assert not (tmp_path / "new").exists()


def test_unknown_example_fails():
    result = subprocess.run(
        [str(SCRIPT), "unbekannt"],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode != 0
    assert result.stdout == ""
    assert result.stderr.splitlines() == [
        "Gültige Beispiele: schichten, abstimmung, rounding"
    ]


@pytest.mark.parametrize(
    "task", [[], ["unbekannt"]], ids=["ohne", "unbekannt"],
)
def test_unknown_rounding_task_fails(tmp_path: Path, task: list[str]):
    result = subprocess.run(
        [str(SCRIPT), "rounding", *task],
        env={**os.environ, "KI_DEV_BEISPIELE": str(tmp_path / "b")},
        capture_output=True, text=True, check=False,
    )
    assert result.returncode != 0
    assert result.stdout == ""
    assert result.stderr.splitlines() == [
        "Gültige Vorgänge für rounding: clean, contradiction"
    ]
    assert not (tmp_path / "b").exists()
