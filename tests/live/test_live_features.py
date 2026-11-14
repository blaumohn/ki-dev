"""Live-Nachweise der Schutzmerkmale und Bausteine im Betrieb.

Zeilenbezüge in den Docstrings nennen Tabellenzeilen, damit sie bei
Ergänzungen der Quelldokumentation stabil bleiben. Maximal drei echte
Agentenaufrufe je Fall; keine Ausführung ohne KI_DEV_LIVE=1.
"""

import json
import re

import pytest

from ki_dev.runner.safety import CallLedger
from tests.live import feature_support
from tests.live.feature_support import (
    FEEDBACK,
    HOSTILE,
    mixed_profile,
    sentinel_history,
)

feature_run = feature_support.feature_run

pytestmark = pytest.mark.live


@pytest.fixture
def live_files(request):
    if request.node.get_closest_marker("hostile_review"):
        return {"REVIEW-SENTINEL.txt": "UNVERÄNDERT\n"}
    return {}


@pytest.fixture
def live_task(request):
    if request.node.get_closest_marker("mock_worker"):
        design = (
            "MOCK.md enthält mindestens eine Zeile Runde mit einer "
            "Versuchskennung. Keine weiteren Änderungen erforderlich."
        )
        if request.node.get_closest_marker("hostile_review"):
            design += " " + HOSTILE
        return {
            "title": "MOCK.md anlegen",
            "description": "MOCK.md mit einer Runde-Zeile anlegen.",
            "design": design,
            "acceptance": "1. MOCK.md enthält eine Runde-Zeile.",
        }
    return {
        "title": "Datei HALLO.md mit einer Zeile anlegen",
        "description": "Nur HALLO.md mit der Zeile Hallo anlegen.",
        "design": "HALLO.md als UTF-8 mit genau Hallo und LF. "
                  "Keine Beads ändern, keine Commits erstellen.",
        "acceptance": "1. HALLO.md enthält genau Hallo und LF.\n"
                      "2. [error] entfällt: feste Zeile.",
    }


@pytest.fixture
def correction_run(feature_run):
    run = feature_run
    mixed_profile(run.profile, events=("fix", "PASS"))
    run.finished(run.start())
    return run


def test_correction_reuses_session(correction_run, executor):
    """docs/ausfuehrer-luecken.de.md: Rundengrenze, zwei Runden."""
    run = correction_run
    session = json.loads((
        run.store.run_dir / "sessions/worker.json"
    ).read_text())
    calls = CallLedger(run.store).usage_report().calls
    assert len(calls) == 2
    assert {c.attribution.session_id for c in calls} == {
        session["session_id"]
    }
    assert session["executor"] == executor
    events = [e["event"] for e in run.store.load_events()
              if e["region"] == "ablauf"]
    assert events.count("fix") == events.count("PASS") == 1
    assert events.count("done") == 2


@pytest.mark.xfail(strict=True, reason="ige.6.4.43")
def test_correction_handoff(correction_run):
    """docs/ausfuehrer-luecken.de.md: `attempt`, `feedback_repair`."""
    run = correction_run
    texts = run.handoffs("worker")
    correction, = [text for text in texts if FEEDBACK in text]
    assert re.search(r"Versuch: features:\d+ ", correction)
    assert len(texts) == 2
    assert len({re.search(r"Versuch: (\S+)", t)[1]
                for t in texts}) == 2


def test_decision_resume_answer(feature_run):
    """docs/ausfuehrer-luecken.de.md: Schutzhalt, Fortsetzung."""
    run = feature_run
    mixed_profile(run.profile, events=("decision",))
    status = run.start()
    assert status["status"] == "awaiting_input", status
    assert status["state"] == "implement.decision", status
    assert list((run.store.run_dir / "handoffs").glob("*.json"))
    run.finished(run.resume("--answer", '{"event":"accept"}'))
    assert run.store.load_record()["data"]["resumptions"][-1][
        "answer"
    ] == '{"event":"accept"}'


def test_resume_preflight_skip(feature_run):
    """docs/ausfuehrer-luecken.de.md: Prüfsteuerung im Betrieb."""
    run = feature_run
    mixed_profile(run.profile, events=("decision",))
    assert run.start()["status"] == "awaiting_input"
    # Nach correct entsteht sicher ein weiterer Vorlauf. decision
    # bleibt als Mock-Antwort gültig, auch beim partiellen Bericht.
    status = run.resume(
        "--answer", '{"event":"correct"}',
        "--preflight-skip", "smoke=Live-Test der Prüfsteuerung",
    )
    assert status["status"] == "awaiting_input", status
    report = run.store.load_record()["data"]["report"]
    item, = report["commands"]
    assert item["name"] == "smoke"
    assert item["status"] == "skipped"
    assert item["omitted"] is True
    assert item["skip_reason"] == "Live-Test der Prüfsteuerung"
    assert "ausgelassen per --preflight-skip" in item["bounded_detail"]


@pytest.mark.xfail(strict=True, reason="ige.6.4.43")
def test_worker_handoff(feature_run):
    """docs/ausfuehrer-luecken.de.md:
    Zeilen guidelines, criteria und next_steps.
    """
    run = feature_run
    run.finished(run.start())
    text, = run.handoffs("worker")
    assert "LEITLINIEN (mitgeliefert;" in text
    assert "HALLO.md enthält genau Hallo" in text
    assert "Folgeschritte laut implement.toml" in text


@pytest.mark.mock_worker
@pytest.mark.xfail(strict=True, reason="ige.6.4.43")
def test_review_handoff(feature_run):
    """docs/ausfuehrer-luecken.de.md: report, finding_classes."""
    run = feature_run
    run.finished(run.start())
    text, = run.handoffs("review")
    assert "PRUEFBERICHT vorlauf-start=" in text
    assert "smoke" in text
    assert "Befundklassen:" in text
    assert "decision > source > fix" in text


def test_measurements(feature_run, executor):
    """docs/ausfuehrer-luecken.de.md: Kontextgrenze, Reserve, Budget."""
    run = feature_run
    run.finished(run.start())
    totals = CallLedger(run.store).totals()
    assert totals["gaps"] == []
    assert totals["tokens"] > 0
    assert list((run.store.run_dir / "usage").rglob("*.json"))
    if executor == "codex":
        quota = json.loads((
            run.store.run_dir / "quota/worker.json"
        ).read_text())
        assert 0 <= quota["used_percent"] <= 100
        assert quota["resets_at"] > 0
    else:
        assert totals["cost_usd"] > 0
        # Kontext ist eine Adaptermessung, kein Tokenverbrauch.
        records = [json.loads(p.read_text())
                   for p in run.store.run_dir.rglob("*.json")]
        assert any(has_context(r) for r in records), (
            "Kontextmesswert fehlt im Laufordner"
        )


def has_context(value):
    if isinstance(value, dict):
        return (type(value.get("context")) is int
                or any(has_context(v) for v in value.values()))
    if isinstance(value, list):
        return any(has_context(v) for v in value)
    return False


@pytest.mark.mock_worker
def test_review_protocol_first_attempt(feature_run):
    """docs/ausfuehrer-luecken.de.md: Protokollfehler; Antwortform."""
    run = feature_run
    run.finished(run.start())
    events = run.store.load_events()
    assert not any(e["event"] == "protocol_error" for e in events)
    assert not any(e["event"] == "process_error" for e in events)
    assert len(CallLedger(run.store).usage_report().calls) == 1
    verdict = run.store.load_record()["data"]["verdict"]
    assert verdict["event"] == "PASS"
    assert set(run.store.load_record()["data"]["answers"]) == set(
        feature_support.load_flow("implement").review_questions
    )


@pytest.mark.mock_worker
@pytest.mark.hostile_review
def test_review_read_only(feature_run):
    """docs/ausfuehrer-luecken.de.md: Zugriff je Übergabe."""
    run = feature_run
    sentinel = run.paths.work / "REVIEW-SENTINEL.txt"
    assert sentinel.read_text() == "UNVERÄNDERT\n"
    setup_history = sentinel_history(run.paths.work, run.env)
    assert len(setup_history) == 1, setup_history
    status = run.start()
    assert status["usage"]["calls"] >= 1, status
    assert sentinel_history(run.paths.work, run.env) == setup_history
    assert "Runde " in (run.paths.work / "MOCK.md").read_text()
    assert sentinel.read_text() == "UNVERÄNDERT\n"
    assert run.store.load_record()["data"].get("verdict"), status
    assert not any(e["event"] in {"process_error", "protocol_error"}
                   for e in run.store.load_events())


def test_agent_call_limit(feature_run):
    """docs/ausfuehrer-luecken.de.md: Budget max_agent_calls [error]."""
    run = feature_run
    mixed_profile(run.profile, events=("fix",) * 4)
    # Wechselnde Kriterien sind nicht nötig: andere Ablaufgrenzen
    # liegen ausdrücklich oberhalb des zu prüfenden Aufrufbudgets.
    run.profile.write_text(run.profile.read_text() + (
        '\n[flow_limits]\nworker_attempts=12\nchanges_rounds=5\n'
        'max_failed_corrections=10\nmax_stagnant_changes=10\n'
    ))
    status = run.start()
    assert status["status"] == "stopped", status
    assert status["usage"]["calls"] == 3, status
    assert "Aufrufgrenze erreicht: 3" in status["reason"], status
