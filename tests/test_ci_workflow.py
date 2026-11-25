"""Der GitHub-Workflow prüft das Projekt wie der lokale Testlauf."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def workflow() -> str:
    return (ROOT / ".github/workflows/tests.yml").read_text(
        encoding="utf-8"
    )


def test_workflow_runs_make_test_on_push_and_pull_request(workflow):
    assert (
        "\non:\n"
        "  push:\n"
        "    branches: [main]\n"
        "  pull_request:\n"
    ) in workflow
    assert "      - run: make test" in workflow.splitlines()


def test_workflow_sets_up_python_312(workflow):
    assert "          python-version: '3.12'" in workflow.splitlines()


def test_workflow_uses_go_version_from_tool_versions(workflow):
    assert (
        "        id: go\n"
        "        run: |\n"
        "          version=$(jq -er '.GO_VERSION' "
        "src/ki_dev/tool-versions.json)\n"
        """          printf 'version=%s\\n' "$version" """
        '>> "$GITHUB_OUTPUT"\n'
    ) in workflow
    assert "          go-version: ${{ steps.go.outputs.version }}" in (
        workflow.splitlines()
    )


def test_workflow_needs_no_secrets_live_tests_or_agent_clis(workflow):
    assert "\npermissions:\n  contents: read\n\n" in workflow
    assert not re.search(r"\$\{\{\s*secrets\b", workflow)
    assert "KI_DEV_LIVE" not in workflow
    assert "setup-agents" not in workflow
