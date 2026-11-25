"""Stichprobe des Musters reihe vor dem Zusammenführen
(ki-dev-ablauf-eydf.3)."""

import json

from ki_dev.flow_ops.reihe import SeriesOps
from tests.series_fixtures import (
    invoke_series,
    rejection,
    result,
    result_path,
    series_fixture,  # noqa: F401
    series_profile,
    set_params,
    summary,
)

PACKAGES = {f"packages/{key}.json" for key in "abc"}


def _start(capsys, series, answers, *, code=0, sample="", **profile):
    workdir, store, _ = series
    path = series_profile(workdir, answers, **profile)
    if sample:
        set_params(path, "sample", sample)
    return invoke_series(
        capsys, store, "start", "x-1", "--run-id", store.run_id,
        "--profile", str(path), code=code,
    )


def _sample(store):
    return store.load_record()["data"]["sample"]


def test_sample_of_two_passes_to_finished(capsys, series):
    workdir, store, _ = series
    out, _ = _start(capsys, series, ["A", "B", "C"], sample="n = 2")
    status = json.loads(out)
    assert status["status"] == "finished"
    assert status["usage"]["calls"] == 4
    drawn = _sample(store)
    packages = [pair["package"] for pair in drawn]
    assert len(set(packages)) == 2
    assert set(packages) <= PACKAGES
    for pair in drawn:
        assert (workdir / pair["result"]) == result_path(
            workdir, pair["package"].removeprefix("packages/")
            .removesuffix(".json"),
        )
    assert summary(workdir)["accepted_sample_rejection"] == []


def test_sample_smaller_series_reviews_all_results(capsys, series):
    _, store, _ = series
    out, _ = _start(capsys, series, ["A", "B", "C"], sample="n = 5")
    assert json.loads(out)["status"] == "finished"
    assert {pair["package"] for pair in _sample(store)} == PACKAGES


def test_sample_without_results_merges_without_review(capsys, series):
    workdir, store, _ = series
    profile = series_profile(workdir, ["", ""])
    set_params(profile, "take", 'pakete = "packages/a.json"')
    out, _ = invoke_series(
        capsys, store, "start", "x-1", "--run-id", store.run_id,
        "--profile", str(profile),
    )
    assert json.loads(out)["status"] == "paused_interactive"
    out, _ = invoke_series(
        capsys, store, "resume", store.run_id,
        "--answer", json.dumps({"event": "skip"}),
    )
    status = json.loads(out)
    assert status["status"] == "finished"
    assert status["usage"]["calls"] == 2
    assert _sample(store) == []
    assert summary(workdir)["results"] == {}


def test_sample_rejects_invalid_count(capsys, series):
    workdir, _, _ = series
    _, err = _start(
        capsys, series, ["A", "B", "C"], sample="n = 0", code=2,
    )
    assert "op.sample.params.n" in err
    assert not (workdir / "results/summary.json").exists()


def _rejected(capsys, series, answers):
    workdir, store, _ = series
    out, _ = _start(
        capsys, series, answers,
        reviews=[rejection("b"), json.dumps({"event": "PASS"})],
    )
    status = json.loads(out)
    assert status["status"] == "paused_interactive"
    assert status["reason"] == (
        "Stichprobe abgelehnt: packages/b.json → "
        "results/accepted/packages/b.json.json: b falsch"
    )
    assert set(status["answers"]) == {"correct", "accept"}
    return {
        key: result_path(workdir, key).stat().st_ino for key in "ac"
    }


def test_rejected_sample_correct_recomputes_named_packages(
    capsys, series,
):
    workdir, store, _ = series
    kept = _rejected(capsys, series, ["A", "B", "C", "B2"])
    out, _ = invoke_series(
        capsys, store, "resume", store.run_id,
        "--answer", json.dumps({"event": "correct"}),
    )
    status = json.loads(out)
    assert status["status"] == "finished", out
    assert status["usage"]["calls"] == 6
    assert result(workdir, "b") == {"name": "B2"}
    for key, inode in kept.items():
        assert result_path(workdir, key).stat().st_ino == inode
    assert {pair["package"] for pair in _sample(store)} == PACKAGES
    assert summary(workdir)["accepted_sample_rejection"] == []


def test_rejected_sample_accept_merges_and_notes_rejection(
    capsys, series,
):
    workdir, store, _ = series
    _rejected(capsys, series, ["A", "B", "C"])
    out, _ = invoke_series(
        capsys, store, "resume", store.run_id,
        "--answer", json.dumps({"event": "accept"}),
    )
    status = json.loads(out)
    assert status["status"] == "finished", out
    assert status["usage"]["calls"] == 4
    findings = [{"package": "packages/b.json", "reason": "b falsch"}]
    assert summary(workdir)["accepted_sample_rejection"] == findings
    assert summary(workdir)["results"]["packages/b.json"] == {
        "name": "B",
    }
    data = store.load_record()["data"]
    assert data["accepted_sample_rejection"] == findings
    history, _ = invoke_series(capsys, store, "history", store.run_id)
    assert "Runde 1            rejected" in history
    assert "Runde 1  Mensch    accept" in history


def test_rejection_names_only_drawn_packages(capsys, series):
    workdir, _, _ = series
    _, err = _start(
        capsys, series, ["A", "B", "C"],
        reviews=[rejection("x")], code=2,
    )
    assert "review.findings.0.package" in err
    assert result(workdir, "b") == {"name": "B"}
    assert not (workdir / "results/summary.json").exists()


def test_rejection_without_findings_is_protocol_error(capsys, series):
    workdir, _, _ = series
    out, _ = _start(
        capsys, series, ["A", "B", "C"],
        reviews=[json.dumps({"event": "rejected"})] * 3,
    )
    reason = json.loads(out)["reason"]
    assert reason.startswith("Protokollfehler (3/3)")
    assert "series.review.findings: required" in reason
    assert not (workdir / "results/summary.json").exists()


def test_review_reads_pairs_without_diff(capsys, series):
    _, store, _ = series
    _start(capsys, series, ["A", "B", "C"])
    turns = store.run_dir / "handoffs" / "turns"
    (handoff,) = turns.glob("*-review.md")
    text = handoff.read_text(encoding="utf-8")
    assert "Diff" in text
    pair = "packages/b.json → results/accepted/packages/b.json.json"
    assert pair in text


def test_discard_repeats_after_abort(series, monkeypatch):
    workdir, _, _ = series
    monkeypatch.chdir(workdir)
    kept = result_path(workdir, "a")
    for path in (kept, result_path(workdir, "b")):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}", encoding="utf-8")
    discard = SeriesOps(None).catalog(None)["series.discard"]
    findings = [{"package": "packages/b.json", "reason": "falsch"}]
    for _ in range(2):
        discard.execute(findings)
    assert not result_path(workdir, "b").exists()
    assert kept.is_file()
