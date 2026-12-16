"""Bausperre: Abfrage ``ki-dev build-status`` gegen echte flock-Halter.

Die Sperre halten eigene Prozesse (echtes fcntl.flock); die Bauskripte
prüft ``tests/test_build_lock_builds.py``.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

import pytest
from plumbum import local

from ki_dev.build_lock import UNREADABLE, build_running, lock_path
from ki_dev.cli import main

ROOT = Path(__file__).resolve().parents[1]

# Hält die Sperre, bis stdin schließt; "empty" sperrt ohne Auskunft
# (Fenster zwischen flock und Schreiben), "garbage" mit undekodierbarer.
HOLDER = """
import fcntl, os, sys
from pathlib import Path
from ki_dev.build_lock import acquire, lock_path
data, kind, repo = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
data.mkdir(parents=True, exist_ok=True)
fd = os.open(lock_path(data), os.O_RDWR | os.O_CREAT)
if kind in ("empty", "garbage"):
    fcntl.flock(fd, fcntl.LOCK_EX)
    os.write(fd, b"\\xff\\xfe" if kind == "garbage" else b"")
else:
    acquire(fd, kind, repo, "abc123def456", os.getpid())
print("ready", flush=True)
sys.stdin.read()
"""


@contextmanager
def hold_lock(data: Path, kind: str = "image", repo: str = "/quelle"):
    """Sperre in eigenem Prozess halten, solange der Block läuft."""
    command = local[sys.executable]["-c", HOLDER, str(data), kind, repo]
    with local.env(PYTHONPATH=str(ROOT / "src")):
        process = command.popen(
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
        )
    try:
        assert process.stdout.readline() == "ready\n"
        yield process
    finally:
        process.stdin.close()
        process.wait(timeout=10)


def wait_for(path: Path, timeout: float = 60) -> None:
    deadline = time.monotonic() + timeout
    while not path.exists():
        assert time.monotonic() < deadline, f"{path} fehlt"
        time.sleep(0.02)


@pytest.fixture
def data(tmp_path, monkeypatch):
    home = tmp_path / "xdg"
    monkeypatch.setenv("XDG_DATA_HOME", str(home))
    return home / "ki-dev"


def status(*args: str) -> int:
    with pytest.raises(SystemExit) as stop:
        main(["build-status", *args])
    return stop.value.code or 0


def test_free_lock_reports_no_build(data, capsys):
    assert status() == 0
    assert capsys.readouterr().out == "kein Bau\n"


@pytest.mark.parametrize(
    ("kind", "word"),
    [("runtime", "Runtime-Bau"), ("image", "Image-Bau")],
)
def test_held_lock_names_kind_and_repo(data, capsys, kind, word):
    with hold_lock(data, kind, "/pfad/repo"):
        assert status() == 3
    out = capsys.readouterr().out
    assert out.startswith(f"Bau läuft: {word} aus /pfad/repo, ")
    assert "Commit abc123def456, PID " in out


def test_wait_returns_when_lock_is_free(data):
    command = local[sys.executable][
        "-c", "from ki_dev.cli import main; main()",
        "build-status", "--wait",
    ]
    variables = {
        "PYTHONPATH": str(ROOT / "src"),
        "XDG_DATA_HOME": str(data.parent),
    }
    with hold_lock(data):
        with local.env(**variables):
            query = command.popen(stdout=subprocess.PIPE, text=True)
        with pytest.raises(subprocess.TimeoutExpired):
            query.wait(timeout=0.5)
    out, _ = query.communicate(timeout=10)
    assert query.returncode == 0
    assert out == "kein Bau\n"


def test_wait_blocks_until_release(data):
    with ThreadPoolExecutor(max_workers=1) as pool:
        with hold_lock(data):
            waiting = pool.submit(build_running, data, True)
            with pytest.raises(TimeoutError):
                waiting.result(timeout=0.5)
        assert waiting.result(timeout=10) is None


@pytest.mark.parametrize("details", ["empty", "garbage"])
def test_held_lock_without_details_stays_busy(data, capsys, details):
    with hold_lock(data, details):
        assert status() == 3
        assert build_running(data, wait=False) == UNREADABLE
    assert capsys.readouterr().out == f"Bau läuft: {UNREADABLE}\n"


def test_free_lock_with_stale_details_is_free(data, capsys):
    """Die Auskunft bleibt liegen; maßgeblich ist nur flock."""
    with hold_lock(data, "runtime"):
        pass
    assert lock_path(data).read_text().startswith("Runtime-Bau")
    assert status() == 0
    assert capsys.readouterr().out == "kein Bau\n"


def test_relative_data_home_fails(monkeypatch, capsys):
    monkeypatch.setenv("XDG_DATA_HOME", "relativ")
    assert status() == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "XDG_DATA_HOME muss ein absoluter Pfad sein" in captured.err


def test_query_creates_no_lock_file(data):
    assert status() == 0
    assert status("--wait") == 0
    assert not data.exists()


@pytest.mark.parametrize("held", [False, True])
def test_query_leaves_existing_lock_file_unchanged(data, held):
    with hold_lock(data, "image"):
        pass
    path = lock_path(data)
    before = (path.read_bytes(), path.stat().st_mtime_ns)
    if held:
        with hold_lock(data, "runtime"):
            before = (path.read_bytes(), path.stat().st_mtime_ns)
            assert status() == 3
    else:
        assert status() == 0
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before


def test_busy_acquire_keeps_details_of_running_build(data, capsys):
    from ki_dev import build_lock  # noqa: PLC0415

    with hold_lock(data, "runtime", "/erster"):
        details = lock_path(data).read_bytes()
        fd = os.open(lock_path(data), os.O_RDWR)
        try:
            code = build_lock.main([
                "acquire", "--fd", str(fd), "--kind", "image",
                "--repo", "/zweiter", "--pid", "1",
            ])
        finally:
            os.close(fd)
        assert lock_path(data).read_bytes() == details
    assert code == build_lock.BUSY
    assert capsys.readouterr().err.startswith(
        "Bau läuft: Runtime-Bau aus /erster, "
    )


def test_runner_does_not_use_build_lock():
    """Läufe starten und fortsetzen ohne Bausperre."""
    users = [
        path for path in (ROOT / "src/ki_dev/runner").rglob("*.py")
        if "build_lock" in path.read_text(encoding="utf-8")
    ]
    assert users == []
