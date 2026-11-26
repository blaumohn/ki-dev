import re

from typer.testing import CliRunner

from ki_dev.cli import app


def test_flow_show_help_names_only_displayable_flows(monkeypatch):
    monkeypatch.setenv("COLUMNS", "120")
    monkeypatch.setenv("NO_COLOR", "1")
    runner = CliRunner()
    help_result = runner.invoke(app, ["flow", "show", "--help"])
    assert help_result.exit_code == 0
    help_text = " ".join(help_result.stdout.split())
    examples = re.search(r"Ablauf, z\. B\. ([^.]+)\.", help_text)
    assert examples is not None, help_text

    for name in re.split(r", | oder | und ", examples[1]):
        result = runner.invoke(app, ["flow", "show", name])
        assert result.exit_code == 0, f"{name}: {result.output}"
        assert result.stdout.startswith("stateDiagram-v2\n")
