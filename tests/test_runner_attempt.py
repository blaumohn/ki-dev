"""Versuchskennung in Übergaben des Paket-Runners."""

import re

from ki_dev.step.projection import Rendering
from tests.test_runner_cli_package import (
    invoke,
    profile,
    writing_mock,
)

pytest_plugins = ["tests.test_runner_cli_package"]


def test_mock_handoff_contains_attempt(tmp_path, project, monkeypatch):
    calls = writing_mock(monkeypatch)
    without_attempt = []
    original = Rendering.text

    def capture(self, state, data, path, attempt=None, **kwargs):
        without_attempt.append(
            original(self, state, data, path, **kwargs)
        )
        return original(self, state, data, path, attempt, **kwargs)

    monkeypatch.setattr(Rendering, "text", capture)
    path = profile(tmp_path, project)
    result = invoke(
        tmp_path, "start", "x-1", "--profile", str(path),
        "--run-id", "r7",
    )
    assert result.exit_code == 0, result.output
    assert calls
    assert len(calls) == len(without_attempt)
    for call, plain in zip(calls, without_attempt, strict=True):
        assert re.fullmatch(r"r7:\d+", call.key)
        lines = call.prompt.splitlines(keepends=True)
        attempt_lines = [line for line in lines if line.startswith(
            "Versuch: "
        )]
        assert len(attempt_lines) == 1
        assert attempt_lines[0].startswith(f"Versuch: {call.key} ")
        assert "".join(
            line for line in lines if line != attempt_lines[0]
        ) == plain
