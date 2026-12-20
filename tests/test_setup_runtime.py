"""Reale Offline-Installation und Neubau bei gleicher Paketversion."""

import os
import shlex
import shutil
import sys
from pathlib import Path

import jsonschema
import plumbum
import pytest
from plumbum import local

from ki_dev.agent_image_sources import TAG_PREFIX, source_image_tag
from tests.agent_container_fakes import deps_label
from tests.test_agent_container_image_tag import launch

ROOT = Path(__file__).resolve().parents[1]
# Der frische venv hat keinen Index: jsonschema für runtime_version und
# plumbum für runtime_cleanup kommen per .pth aus der Testumgebung,
# hinter den Paketen des venv.
COMPOSE_FILES = (
    "compose.yaml",
    "compose.fresh.yaml",
    "compose.transcripts.yaml",
    "compose.workdir.yaml",
)
DEPENDENCIES = "".join(
    f"{path}\n" for path in dict.fromkeys(
        str(Path(module.__file__).parents[1])
        for module in (jsonschema, plumbum)
    )
)
READ_TAG = (
    "from ki_dev.agent_image_sources import image_tag; "
    "print(image_tag())"
)


@pytest.fixture
def project(tmp_path):
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    shutil.copy(ROOT / "scripts/setup-runtime.sh", repo / "scripts")
    shutil.copy(ROOT / "scripts/agent-container", repo / "scripts")
    shutil.copytree(ROOT / "scripts/lib", repo / "scripts/lib")
    for name in COMPOSE_FILES:
        shutil.copy(ROOT / name, repo)
    shutil.copytree(
        ROOT / "docker/agent-settings", repo / "docker/agent-settings"
    )
    shutil.copy(ROOT / "Makefile", repo)
    # Wheel-Backend ohne Downloads oder Build-Abhängigkeiten.
    (repo / "pyproject.toml").write_text(
        '[build-system]\nrequires = []\nbuild-backend = "backend"\n'
        'backend-path = ["."]\n'
        # Felder des Abhängigkeits-Hashes (agent-deps); das Extra
        # installiert pip nicht.
        '[project]\nname = "ki-dev"\nversion = "0.0.1"\n'
        'dependencies = []\n'
        '[project.optional-dependencies]\ntest = ["nur-im-hash"]\n'
    )
    (repo / "backend.py").write_text(
        "import os, time\n"
        "from pathlib import Path\n"
        "from zipfile import ZipFile\n"
        "def build_wheel(wheel_directory, config_settings=None, "
        "metadata_directory=None):\n"
        # Mit TEST_BUILD_GATE wartet der Bau auf GATE/go; GATE/fail
        # lässt ihn scheitern.
        " gate = os.environ.get('TEST_BUILD_GATE')\n"
        " if gate:\n"
        "  Path(gate, 'started').touch()\n"
        "  while not Path(gate, 'go').exists(): time.sleep(0.05)\n"
        "  if Path(gate, 'fail').exists(): raise RuntimeError('fail')\n"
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
        f"  wheel.writestr('test_deps.pth', {DEPENDENCIES!r})\n"
        "  wheel.writestr(prefix + 'RECORD', '')\n"
        " return name\n"
    )
    (repo / "ki_dev").mkdir()
    (repo / "ki_dev/__init__.py").write_text('VALUE = "first"\n')
    (repo / "ki_dev/cli.py").write_text(
        "from . import VALUE\ndef main():\n print(VALUE)\n"
    )
    for module in ("runtime_version.py", "agent_image_sources.py",
                   "tool_versions.py", "config_sources.py",
                   "runtime_cleanup.py", "runs_dirs.py", "run_store.py",
                   "run_folders.py", "xdg_paths.py"):
        shutil.copy(ROOT / "src/ki_dev" / module, repo / "ki_dev")
    # Ort des Helferaufrufs der Bausperre in setup-runtime.sh.
    (repo / "src/ki_dev").mkdir(parents=True)
    shutil.copy(ROOT / "src/ki_dev/build_lock.py", repo / "src/ki_dev")
    # Bauquellen des Agent-Image-Tags (agent-image).
    shutil.copy(
        ROOT / "src/ki_dev/tool-versions.json", repo / "src/ki_dev"
    )
    (repo / "docker/agent").mkdir(parents=True)
    (repo / "docker/agent/Dockerfile").write_text("FROM scratch\n")
    (repo / ".gitignore").write_text("__pycache__/\n")
    git(repo, "init", "-q")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "Stand")
    return repo


def git(repo, *args):
    command = local["git"][
        "-C", str(repo), "-c", "user.name=Test",
        "-c", "user.email=test@example.invalid", *args,
    ]
    return command.run(timeout=30)[1]


def setup(repo, user_dir, data_home="", *, path=None):
    make = local.which("make")
    with (
        local.cwd(repo),
        local.env(
            HOME=str(user_dir),
            XDG_DATA_HOME=data_home,
            # Laufwurzel der Bereinigung, nie die des Testnutzers.
            XDG_STATE_HOME=str(user_dir / ".local/state"),
            KI_DEV_SETUP_PYTHON=sys.executable,
            PIP_NO_INDEX="1",
            PIP_CONFIG_FILE="/dev/null",
            PYTHONPATH="",
            PATH=path or os.environ["PATH"],
        ),
    ):
        return local[str(make)].run(
            args=["setup-runtime"], retcode=None, timeout=120
        )


def current(data):
    """Versionsordner, auf den DATA/current zeigt."""
    return (data / "current").resolve()


@pytest.mark.parametrize("custom_xdg", [False, True])
def test_install_and_update_are_independent_of_repo(
    project, tmp_path, custom_xdg
):
    user_dir = tmp_path / "user with spaces"
    data_home = str(tmp_path / "data") if custom_xdg else ""
    code, _, error = setup(project, user_dir, data_home)
    assert code == 0, error
    root = Path(data_home) if data_home else user_dir / ".local/share"
    data = root / "ki-dev"
    link = user_dir / ".local/bin/ki-dev"
    assert link.is_symlink()
    assert link.readlink() == data / "current/venv/bin/ki-dev"
    command = local[str(link)]
    with local.env(PYTHONPATH=str(project), PYTHONHOME="/wrong"):
        assert command().strip() == "first"
    (project / "ki_dev/__init__.py").write_text('VALUE = "second"\n')
    assert command().strip() == "first"
    code, _, error = setup(project, user_dir, data_home)
    assert code == 0, error
    assert command().strip() == "second"
    version = current(data)
    installed = local[str(version / "venv/bin/python")](
        "-I", "-c", "import ki_dev; print(ki_dev.__file__)"
    ).strip()
    assert Path(installed).is_relative_to(version)
    deps = deps_label(project / "pyproject.toml")
    assert (version / "agent-deps").read_text() == f"{deps}\n"
    assert not (project / ".venv").exists()
    launcher = version / "agent-container"
    for name in COMPOSE_FILES:
        copied = (launcher / name).read_bytes()
        assert copied == (project / name).read_bytes()


@pytest.mark.parametrize("conflict", ["file", "symlink"])
def test_foreign_entry_point_is_preserved(project, tmp_path, conflict):
    user_dir = tmp_path / "user"
    link = user_dir / ".local/bin/ki-dev"
    link.parent.mkdir(parents=True)
    if conflict == "file":
        link.write_text("foreign")
    else:
        link.symlink_to(tmp_path / "foreign")
    code, _, error = setup(project, user_dir)
    assert code != 0
    assert "gehört nicht" in error
    if conflict == "file":
        assert link.read_text() == "foreign"
    else:
        assert link.readlink() == tmp_path / "foreign"
    assert not (user_dir / ".local/share/ki-dev").exists()


def test_runtime_cannot_be_installed_inside_repo(project, tmp_path):
    code, _, error = setup(project, tmp_path / "user", str(project))
    assert code != 0
    assert "außerhalb" in error
    assert not (project / "ki-dev").exists()


def test_build_ignores_running_ki_dev(project, tmp_path):
    """Erster Bau ohne Kandidaten: kein pgrep, kein ps, kein Warten."""
    bin_dir = tmp_path / "fake-bin"
    bin_dir.mkdir()
    calls = shlex.quote(str(bin_dir / "calls"))
    for name in ("pgrep", "ps"):
        script = bin_dir / name
        script.write_text(
            f"#!/bin/sh\necho {name} >> {calls}\n"
            "echo '4711 python -m ki_dev.cli -f implement'\nexit 0\n"
        )
        script.chmod(0o755)
    user_dir = tmp_path / "user"
    path = f"{bin_dir}{os.pathsep}{os.environ['PATH']}"
    code, _, error = setup(project, user_dir, path=path)
    assert code == 0, error
    assert not (bin_dir / "calls").exists()
    link = local[str(user_dir / ".local/bin/ki-dev")]
    assert link().strip() == "first"


def test_version_stores_and_reads_its_agent_image(project, tmp_path):
    user_dir = tmp_path / "user"
    code, _, error = setup(project, user_dir)
    assert code == 0, error
    version = current(user_dir / ".local/share/ki-dev")
    tag = source_image_tag(project)
    assert (version / "agent-image").read_text() == f"{tag}\n"
    # Ein anderer gültiger Tag belegt, dass image_tag die Ablage liest.
    stored = TAG_PREFIX + "c" * 64
    (version / "agent-image").write_text(f"{stored}\n")
    python = local[str(version / "venv/bin/python")]
    assert python("-I", "-c", READ_TAG) == f"{stored}\n"
    assert python(
        "-I", "-m", "ki_dev.agent_image_sources", "image-tag"
    ) == f"{stored}\n"


def test_launcher_and_runner_of_version_use_checkout_tag(
    project, tmp_path
):
    user_dir = tmp_path / "user"
    code, _, error = setup(project, user_dir)
    assert code == 0, error
    version = current(user_dir / ".local/share/ki-dev")
    tag = f"{source_image_tag(project)}\n"
    python = local[str(version / "venv/bin/python")]
    assert python("-I", "-c", READ_TAG) == tag
    assert launch(version / "agent-container")[:2] == (0, tag)


def test_version_without_agent_image_stays_listed_and_usable(
    project, tmp_path
):
    user_dir = tmp_path / "user"
    data = user_dir / ".local/share/ki-dev"
    assert setup(project, user_dir)[0] == 0
    old = current(data)
    (old / "agent-image").unlink()
    (project / "ki_dev/__init__.py").write_text('VALUE = "second"\n')
    assert setup(project, user_dir)[0] == 0
    runtime = local[str(current(data) / "venv/bin/python")][
        "-I", "-m", "ki_dev.runtime_version"
    ]
    with local.env(HOME=str(user_dir), XDG_DATA_HOME=""):
        assert old.name in runtime("list")
        runtime("use", old.name)
    assert current(data) == old


def test_failed_tag_leaves_no_version(project, tmp_path):
    (project / "docker/agent/Dockerfile").unlink()
    user_dir = tmp_path / "user"
    code, _, error = setup(project, user_dir)
    assert code != 0
    assert "docker/agent/Dockerfile" in error
    versions = user_dir / ".local/share/ki-dev/versions"
    assert list(versions.iterdir()) == []
    assert not (user_dir / ".local/bin/ki-dev").exists()
