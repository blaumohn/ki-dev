"""Testmodule dürfen keine Plugins für die gesamte Suite anmelden."""

import ast
from pathlib import Path

import pytest


def assert_no_pytest_plugins(root):
    violations = []
    for path in sorted(root.rglob("test_*.py")):
        tree = ast.parse(
            path.read_text(encoding="utf-8"), filename=str(path)
        )
        for node in ast.walk(tree):
            if (isinstance(node, ast.Name)
                    and node.id == "pytest_plugins"
                    and isinstance(node.ctx, ast.Store)):
                violations.append(f"{path}:{node.lineno}")
    assert not violations, (
        "pytest_plugins zugewiesen: " + ", ".join(violations)
    )


def test_testmodules_do_not_register_plugins():
    assert_no_pytest_plugins(Path(__file__).parent)


def test_assignment_reports_file_and_line(tmp_path):
    path = tmp_path / "test_example.py"
    path.write_text(
        '\npytest_plugins = ["example"]\n', encoding="utf-8"
    )
    with pytest.raises(AssertionError, match=r"test_example\.py:2"):
        assert_no_pytest_plugins(tmp_path)
