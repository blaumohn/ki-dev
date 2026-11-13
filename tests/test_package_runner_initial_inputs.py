"""Erfasste Eingaben sind vor der ersten Wirkung dauerhaft im Lauf."""

from dataclasses import replace

import pytest

from ki_dev.run_store import RunStore
from tests.package_fixtures import catalog
from tests.test_package_runner import runner


@pytest.mark.parametrize("explicit", [False, True])
def test_initial_inputs_survive_interruption_before_first_artifact(
    tmp_path, monkeypatch, explicit,
):
    specs = catalog()
    captures = []

    def capture():
        captures.append("captured")
        return " x "

    specs["text.normalize"] = replace(
        specs["text.normalize"], input_defaults={"source": capture},
    )
    run = runner(tmp_path, specs=specs)

    def interrupted(*args):
        raise SystemExit("vor dem ersten Artefakt")

    with monkeypatch.context() as patch:
        patch.setattr(RunStore, "write_artifact", interrupted)
        with pytest.raises(SystemExit):
            run.start({"source": " y "} if explicit else {})
    source = " y " if explicit else " x "
    assert run.store.load_record()["data"]["source"] == source
    result = runner(tmp_path, specs=specs).resume()
    assert result["state"] == "accepted"
    assert result["data"]["source"] == source
    assert captures == ([] if explicit else ["captured"])
