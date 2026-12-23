"""Gemeinsame Testumgebung."""

from __future__ import annotations

import pytest

# Anforderungstests: --spec, Marker requirement/control
# (make spec-test).
pytest_plugins = ["tests.spec.plugin"]


@pytest.fixture(autouse=True)
def claude_quota_dir(tmp_path_factory, monkeypatch):
    """5h-Messwerte des Claude-Adapters nie unter ``~/.cache``."""
    root = tmp_path_factory.mktemp("claude-quota")
    monkeypatch.setattr(
        "ki_dev.adapter.executors.claude_cli.DEFAULT_QUOTA_DIR", root
    )
    return root


@pytest.fixture(autouse=True)
def git_identity(tmp_path_factory, monkeypatch):
    """Eigene globale Git-Konfiguration: der Start verlangt eine
    Identität, und auf dem Host gälte sonst die des Nutzers."""
    config = tmp_path_factory.mktemp("git") / "config"
    config.write_text(
        "[user]\n\tname = test\n\temail = test@example.invalid\n"
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    return config


@pytest.fixture(autouse=True)
def state_home(tmp_path_factory, monkeypatch):
    """Laufdaten ohne ``--runs-dir`` nie im echten Zustandsordner."""
    root = tmp_path_factory.mktemp("state")
    monkeypatch.setenv("XDG_STATE_HOME", str(root))
    return root


@pytest.fixture(autouse=True)
def data_home(tmp_path_factory, monkeypatch):
    """Transkripte ohne ``--dir`` nie im echten Datenordner."""
    root = tmp_path_factory.mktemp("data")
    monkeypatch.setenv("XDG_DATA_HOME", str(root))
    return root


@pytest.fixture(autouse=True)
def scaffold_flows_only(monkeypatch):
    """Abläufe und Vorlagen aus dem Gerüst, nie aus einem externen
    Paket der Umgebung (``KI_DEV_FLOW_PATH``); Tests, die es
    brauchen, setzen es selbst."""
    monkeypatch.delenv("KI_DEV_FLOW_PATH", raising=False)


@pytest.fixture(autouse=True)
def setup_check_off(request, monkeypatch):
    """Einrichtungsprüfung und Laufbasis-Prüfung des Starts nur mit
    Marker ``real_setup``: Viele Tests ersetzen den gelesenen Vorgang,
    haben kein bd und ihr Repo steht nicht auf target_ref."""
    if request.node.get_closest_marker("real_setup"):
        return
    for name in (
        "runner.cli.check_setup", "runner.cli.check_lengths",
        "runner.cli.check_base", "handoff.assemble.check_inputs",
    ):
        monkeypatch.setattr(f"ki_dev.{name}", lambda *_, **__: None)
    monkeypatch.setattr(
        "ki_dev.runner.cli.finalization_base",
        lambda _source, _ref, head: head,
    )


@pytest.fixture
def image_present(monkeypatch):
    """Startprüfung des Agent-Images besteht; Tests mit Launcher-Doubles
    prüfen andere Vorgaben (die Image-Prüfung testet
    ``test_container_image_check.py``)."""
    monkeypatch.setattr(
        "ki_dev.runner.container.check_image",
        lambda *_: None,
    )
