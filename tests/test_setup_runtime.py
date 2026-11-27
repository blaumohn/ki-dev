"""Reale Offline-Installation und Update bei gleicher Paketversion."""

import os
import shlex
import shutil
import sys
from pathlib import Path

import pytest
from plumbum import local

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def project(tmp_path):
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    shutil.copy(ROOT / "scripts/setup-runtime.sh", repo / "scripts")
    shutil.copy(ROOT / "scripts/agent-container", repo / "scripts")
    shutil.copytree(ROOT / "scripts/lib", repo / "scripts/lib")
    for name in (
        "compose.yaml",
        "compose.beads.yaml",
        "compose.fresh.yaml",
        "compose.workdir.yaml",
    ):
        shutil.copy(ROOT / name, repo)
    shutil.copytree(
        ROOT / "docker/agent-settings", repo / "docker/agent-settings"
    )
    shutil.copy(ROOT / "Makefile", repo)
    # Wheel-Backend ohne Downloads oder Build-Abhängigkeiten.
    (repo / "pyproject.toml").write_text(
        '[build-system]\nrequires = []\nbuild-backend = "backend"\n'
        'backend-path = ["."]\n'
    )
    (repo / "backend.py").write_text(
        "from pathlib import Path\n"
        "from zipfile import ZipFile\n"
        "def build_wheel(wheel_directory, config_settings=None, "
        "metadata_directory=None):\n"
        " name = 'ki_dev-0.0.1-py3-none-any.whl'\n"
        " prefix = 'ki_dev-0.0.1.dist-info/'\n"
        " with ZipFile(Path(wheel_directory) / name, 'w') as wheel:\n"
        "  for path in Path('ki_dev').glob('*.py'):\n"
        "   wheel.write(path, str(path))\n"
        "  wheel.writestr(prefix + 'METADATA', "
        "'Metadata-Version: 2.1\\nName: ki-dev\\nVersion: 0.0.1\\n')\n"
        "  wheel.writestr(prefix + 'WHEEL', "
        "'Wheel-Version: 1.0\\nGenerator: test\\n' "
        "'Root-Is-Purelib: true\\nTag: py3-none-any\\n')\n"
        "  wheel.writestr(prefix + 'entry_points.txt', "
        "'[console_scripts]\\nki-dev = ki_dev.cli:main\\n')\n"
        "  wheel.writestr(prefix + 'RECORD', '')\n"
        " return name\n"
    )
    (repo / "ki_dev").mkdir()
    (repo / "ki_dev/__init__.py").write_text('VALUE = "first"\n')
    (repo / "ki_dev/cli.py").write_text(
        "from . import VALUE\ndef main():\n print(VALUE)\n"
    )
    return repo


@pytest.fixture
def pgrep(tmp_path):
    """Je Aufruf eigene Fakes für pgrep und ps vor dem System-PATH.

    ``listing`` sind Zeilen „PID Befehlszeile“: pgrep gibt die PIDs aus,
    ps die Zeilen. Beide schreiben ihre Argumente nach ``calls``.
    """
    count = 0

    def fake(listing="", code=1):
        nonlocal count
        count += 1
        bin_dir = tmp_path / f"fake-bin-{count}"
        bin_dir.mkdir()
        lines = listing.splitlines()
        pids = "".join(f"{line.split()[0]}\n" for line in lines)
        write_fake(bin_dir / "pgrep", pids, code)
        write_fake(bin_dir / "ps", listing, 0)
        fake.calls = bin_dir / "calls"
        return f"{bin_dir}{os.pathsep}{os.environ['PATH']}"

    fake.no_match = fake()
    return fake


def write_fake(script, output, code):
    calls = shlex.quote(str(script.parent / "calls"))
    script.write_text(
        "#!/bin/sh\n"
        f"printf '%s' {script.name} >> {calls}\n"
        f"printf ' <%s>' \"$@\" >> {calls}\necho >> {calls}\n"
        f"printf '%s' {shlex.quote(output)}\nexit {code}\n"
    )
    script.chmod(0o755)


def setup(repo, user_dir, data_home="", *, path, force=""):
    make = local.which("make")
    with (
        local.cwd(repo),
        local.env(
            HOME=str(user_dir),
            XDG_DATA_HOME=data_home,
            KI_DEV_SETUP_PYTHON=sys.executable,
            PIP_NO_INDEX="1",
            PIP_CONFIG_FILE="/dev/null",
            PYTHONPATH="",
            PATH=path,
            KI_DEV_SETUP_FORCE=force,
        ),
    ):
        return local[str(make)].run(
            args=["setup-runtime"], retcode=None, timeout=120
        )


@pytest.mark.parametrize("custom_xdg", [False, True])
def test_install_and_update_are_independent_of_repo(
    project, tmp_path, pgrep, custom_xdg
):
    user_dir = tmp_path / "user with spaces"
    data_home = str(tmp_path / "data") if custom_xdg else ""
    code, _, error = setup(
        project, user_dir, data_home, path=pgrep.no_match
    )
    assert code == 0, error
    root = Path(data_home) if data_home else user_dir / ".local/share"
    runtime = root / "ki-dev/venv"
    link = user_dir / ".local/bin/ki-dev"
    assert link.is_symlink()
    assert link.readlink() == runtime / "bin/ki-dev"
    command = local[str(link)]
    with local.env(PYTHONPATH=str(project), PYTHONHOME="/wrong"):
        assert command().strip() == "first"
    (project / "ki_dev/__init__.py").write_text('VALUE = "second"\n')
    assert command().strip() == "first"
    code, _, error = setup(
        project, user_dir, data_home, path=pgrep.no_match
    )
    assert code == 0, error
    assert command().strip() == "second"
    installed = local[str(runtime / "bin/python")](
        "-I", "-c", "import ki_dev; print(ki_dev.__file__)"
    ).strip()
    assert Path(installed).is_relative_to(runtime)
    assert not (project / ".venv").exists()


@pytest.mark.parametrize("conflict", ["file", "symlink"])
def test_foreign_entry_point_is_preserved(
    project, tmp_path, pgrep, conflict
):
    user_dir = tmp_path / "user"
    link = user_dir / ".local/bin/ki-dev"
    link.parent.mkdir(parents=True)
    if conflict == "file":
        link.write_text("foreign")
    else:
        link.symlink_to(tmp_path / "foreign")
    code, _, error = setup(project, user_dir, path=pgrep.no_match)
    assert code != 0
    assert "gehört nicht" in error
    if conflict == "file":
        assert link.read_text() == "foreign"
    else:
        assert link.readlink() == tmp_path / "foreign"
    assert not (user_dir / ".local/share/ki-dev").exists()


def test_runtime_cannot_be_installed_inside_repo(
    project, tmp_path, pgrep
):
    code, _, error = setup(
        project, tmp_path / "user", str(project), path=pgrep.no_match
    )
    assert code != 0
    assert "außerhalb" in error
    assert not (project / "ki-dev/venv").exists()


def test_existing_non_venv_is_preserved(project, tmp_path, pgrep):
    data = tmp_path / "data"
    runtime = data / "ki-dev/venv"
    runtime.mkdir(parents=True)
    marker = runtime / "foreign.txt"
    marker.write_text("preserve")
    code, _, error = setup(
        project, tmp_path / "user", str(data), path=pgrep.no_match
    )
    assert code != 0
    assert "kein venv" in error
    assert marker.read_text() == "preserve"


RUNNING = (
    "  4711 python -m ki_dev.cli -f implement start\n"
    "4712 /w/.venv/bin/python /w/.venv/bin/ki-dev -f map start\n"
)


def install_state(user_dir):
    """Beobachtbarer Installationsstand: venv, Launcher und Link."""
    root = user_dir / ".local/share/ki-dev"
    link = user_dir / ".local/bin/ki-dev"
    files = sorted(map(str, root.rglob("*"))) if root.exists() else None
    return files, link.readlink() if link.is_symlink() else None


@pytest.mark.parametrize("installed", [False, True])
def test_running_ki_dev_blocks_before_any_change(
    project, tmp_path, pgrep, installed
):
    user_dir = tmp_path / "user"
    if installed:
        code, _, error = setup(project, user_dir, path=pgrep.no_match)
        assert code == 0, error
        init = project / "ki_dev/__init__.py"
        init.write_text('VALUE = "second"\n')
    before = install_state(user_dir)
    code, _, error = setup(project, user_dir, path=pgrep(RUNNING, 0))
    assert code != 0
    assert "setup-runtime: ki-dev läuft noch" in error
    assert "  4711 python -m ki_dev.cli -f implement start" in error
    assert "4712 /w/.venv/bin/python /w/.venv/bin/ki-dev -f" in error
    assert "KI_DEV_SETUP_FORCE=1" in error
    assert install_state(user_dir) == before
    if installed:
        link = local[str(user_dir / ".local/bin/ki-dev")]
        assert link().strip() == "first"


def test_force_installs_despite_running_ki_dev(
    project, tmp_path, pgrep
):
    user_dir = tmp_path / "user"
    code, _, error = setup(
        project, user_dir, path=pgrep(RUNNING, 0), force="1"
    )
    assert code == 0, error
    assert "KI_DEV_SETUP_FORCE=1" in error
    link = local[str(user_dir / ".local/bin/ki-dev")]
    assert link().strip() == "first"


def test_force_requires_exact_value(project, tmp_path, pgrep):
    user_dir = tmp_path / "user"
    code, _, error = setup(
        project, user_dir, path=pgrep(RUNNING, 0), force="0"
    )
    assert code != 0
    assert "ki-dev läuft noch" in error
    assert install_state(user_dir) == (None, None)


def tools_without_pgrep(tmp_path):
    """PATH nur mit den Werkzeugen bis zur Sperre, ohne pgrep."""
    bin_dir = tmp_path / "no-pgrep"
    bin_dir.mkdir()
    for name in ("bash", "dirname"):
        (bin_dir / name).symlink_to(local.which(name))
    return str(bin_dir)


@pytest.mark.parametrize("cause", ["missing", "error"])
def test_unusable_pgrep_fails_safe(project, tmp_path, pgrep, cause):
    user_dir = tmp_path / "user"
    if cause == "missing":
        path = tools_without_pgrep(tmp_path)
    else:
        path = pgrep("pgrep: kaputt\n", 3)
    code, _, error = setup(project, user_dir, path=path)
    assert code != 0
    assert "pgrep nicht aufrufbar" in error
    assert "KI_DEV_SETUP_FORCE=1" in error
    assert install_state(user_dir) == (None, None)


def test_long_command_line_is_truncated(project, tmp_path, pgrep):
    line = "4711 python -m ki_dev.cli " + "x" * 300
    code, _, error = setup(
        project, tmp_path / "user", path=pgrep(line + "\n", 0)
    )
    assert code != 0
    assert line[:200] in error
    assert line[:201] not in error


def test_detection_calls(project, tmp_path, pgrep):
    path = pgrep(RUNNING, 0)
    code, _, _ = setup(project, tmp_path / "user", path=path)
    assert code != 0
    assert pgrep.calls.read_text().splitlines() == [
        "pgrep <-f> <--> <ki_dev[.]cli|bin/ki-dev( |$)>",
        "ps <-o> <pid=,args=> <-p> <4711,4712>",
    ]


@pytest.mark.parametrize(
    ("command", "running"),
    [
        ("python -m ki_dev.cli -f implement", True),
        ("/w/.venv/bin/python /w/.venv/bin/ki-dev -f map", True),
        ("/home/u/.local/bin/ki-dev", True),
        ("bash scripts/setup-runtime.sh", False),
        ("vim /w/.venv/bin/ki-dev-notizen", False),
    ],
)
def test_pattern_matches_ki_dev_entry_points(command, running):
    pattern = "ki_dev[.]cli|bin/ki-dev( |$)"
    grep = local["grep"]["-Eq", "--", pattern]
    code = (grep << command + "\n").run(retcode=None)[0]
    assert (code == 0) == running


def test_real_tools_report_venv_console_script(project, tmp_path):
    """Echtes pgrep und ps finden das Konsolenskript aus make setup."""
    entry = tmp_path / "w/.venv/bin/ki-dev"
    entry.parent.mkdir(parents=True)
    entry.write_text("sleep 60\n:\n")
    process = local["sh"].popen([str(entry), "-f", "probe"])
    try:
        code, _, error = setup(
            project, tmp_path / "user", path=os.environ["PATH"]
        )
    finally:
        process.kill()
        process.wait()
    assert code != 0
    assert f"  {process.pid} " in error
    assert f" {entry} -f probe\n" in error
    assert install_state(tmp_path / "user") == (None, None)
