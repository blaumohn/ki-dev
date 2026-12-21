"""Ablaufpaket ``workflows/blindtest`` (ki-dev-ablauf-sd2d.22.14)."""

import importlib.util
import json
import shutil

import pytest
from plumbum import local

from ki_dev.adapter.executors import Effort, TurnResult, TurnStatus
from ki_dev.cli import main
from ki_dev.handoff.package_functions import Context
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.run_store import RunStore
from ki_dev.runner import cli
from tests.agent_session_factory import agent_session
from tests.executor_specs import BOOKED
from tests.executors.test_openai_http import ModelServer, completion
from tests.executors.test_openai_http import (
    server as server,  # noqa: F401
)
from tests.series_fixtures import PASS, ROOT

TEXT = "ki-dev führt KI-Agenten durch einen festen Ablauf.\n"


def _load_ops():
    path = ROOT / "workflows/blindtest/blindtest.py"
    spec = importlib.util.spec_from_file_location("blindtest_ops", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


OPS = _load_ops()


def question(number):
    return f"Frage {number:02d}: Was macht ki-dev?\n"


def marker(number):
    return f"SOLL-MARKER-{number:02d}"


def prepare(tmp_path, monkeypatch, questions=2):
    """Paketkopie, Datenordner als Git-Repo und RunStore des Pakets."""
    package = tmp_path / "blindtest"
    shutil.copytree(ROOT / "workflows/blindtest", package)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("KI_DEV_FLOW_PATH", str(package))
    issue = BeadInput(id="x-1", title="Blindtest", description="Probe")
    monkeypatch.setattr(cli, "read_issue", lambda *_: issue)
    monkeypatch.setattr(cli, "_finalizer", lambda _: None)
    workdir = tmp_path / "data"
    (workdir / "fragen").mkdir(parents=True)
    git = local["git"]
    git.run(("init", "-q"), cwd=workdir, timeout=10)
    git.run(
        (
            "-c", "user.name=Test",
            "-c", "user.email=test@example.invalid",
            "commit", "--allow-empty", "-qm", "Basis",
        ),
        cwd=workdir, timeout=10,
    )
    (workdir / "README.md").write_text(TEXT, "utf-8")
    expected = []
    for number in range(1, questions + 1):
        name = f"fragen/{number:02d}.txt"
        (workdir / name).write_text(question(number), "utf-8")
        expected.append(f"## {name}\n{marker(number)}\n")
    (workdir / "soll.md").write_text("\n".join(expected), "utf-8")
    (workdir / "pyproject.toml").write_text(
        "[tool.ki-dev.handoff]\nbase_max_chars = 12000\n", "utf-8",
    )
    return workdir, RunStore(tmp_path / "runs", "blindtest")


@pytest.fixture(name="blindtest")
def blindtest_fixture(tmp_path, monkeypatch):
    return prepare(tmp_path, monkeypatch)


def reply(antwort="steht nicht im Text", beleg=""):
    return json.dumps({
        "event": "submitted",
        "answer": {"antwort": antwort, "beleg": beleg},
    })


def write_profile(workdir, worker, reviews=(PASS,)):
    path = workdir.parent / "profile.toml"
    path.write_text(
        f'workdir = {json.dumps(str(workdir))}\n'
        'access_profile = "read"\n'
        f'[worker]\n{worker}'
        '[review]\nexecutor = "mock"\n'
        f'answers = {json.dumps(list(reviews))}\n'
        '[finalization]\n'
        f'target_workdir = {json.dumps(str(workdir))}\n'
        'target_ref = "HEAD"\ncommit_message = "Ergebnis"\n',
        "utf-8",
    )
    return path


def http_worker(server: ModelServer):
    return (
        'executor = "openai-http"\nmodel = "lokal"\nmax_tokens = 512\n'
        f'base_url = {json.dumps(server.base_url)}\n'
    )


def mock_worker(answers):
    return f'executor = "mock"\nanswers = {json.dumps(list(answers))}\n'


def invoke(capsys, store, *args):
    with pytest.raises(SystemExit) as raised:
        main(["-f", "blindtest", *args, "--runs-dir", str(store.root)])
    out, err = capsys.readouterr()
    assert raised.value.code == 0, (out, err)
    return json.loads(out)


def start(capsys, store, profile):
    return invoke(
        capsys, store, "start", "x-1", "--run-id", store.run_id,
        "--profile", str(profile),
    )


def summary(workdir):
    path = workdir / "results/summary.json"
    return json.loads(path.read_text(encoding="utf-8"))


def test_reader_gets_text_and_question_without_expected_answer(
    capsys, blindtest, server,
):
    workdir, store = blindtest
    server.replies.extend(
        (200, completion(reply())) for _ in range(2)
    )

    profile = write_profile(workdir, http_worker(server))
    status = start(capsys, store, profile)

    assert status["status"] == "finished"
    assert len(server.requests) == 2
    for number, request in enumerate(server.requests, start=1):
        content = "\n".join(m["content"] for m in request["messages"])
        assert TEXT in content
        assert question(number) in content
        assert "SOLL-MARKER" not in content


def test_rejected_answer_feeds_back_and_halts_after_attempts(
    capsys, blindtest, server,
):
    workdir, store = blindtest
    bad = json.dumps({"event": "submitted", "answer": {"antwort": " "}})
    server.replies.extend((200, completion(bad)) for _ in range(2))
    message = OPS.check_answer(
        Context(workdir, {"answer": {"antwort": " "}})
    )["meldung"]

    profile = write_profile(workdir, http_worker(server))
    status = start(capsys, store, profile)

    first, second = (
        request["messages"][-1]["content"]
        for request in server.requests
    )
    assert question(1) in first and question(1) in second
    assert "Prüfmeldung:" not in first
    assert f"Prüfmeldung: {message}" in second
    assert status["status"] == "paused_interactive"
    assert status["reason"] == f"fragen/01.txt: {message}"


_RAW = "ROHWERT-4711"


@pytest.mark.parametrize(
    ("answer", "fields"),
    [
        (_RAW, ["answer"]),
        ([_RAW], ["answer"]),
        ({"beleg": _RAW}, ["antwort"]),
        ({"antwort": "", "beleg": _RAW}, ["antwort"]),
        ({"antwort": " \n\t", "beleg": _RAW}, ["antwort"]),
        ({"antwort": 4711, "beleg": _RAW}, ["antwort"]),
        ({"antwort": _RAW}, ["beleg"]),
        ({"antwort": _RAW, "beleg": 4711}, ["beleg"]),
        ({"antwort": _RAW, "beleg": None}, ["beleg"]),
        ({}, ["antwort", "beleg"]),
        ({"antwort": [_RAW], "beleg": [_RAW]}, ["antwort", "beleg"]),
    ],
    ids=[
        "string", "list", "antwort-missing", "antwort-empty",
        "antwort-blank", "antwort-number", "beleg-missing",
        "beleg-number", "beleg-null", "both-missing", "both-lists",
    ],
)
def test_check_answer_rejects_with_field_paths(
    tmp_path, answer, fields,
):
    result = OPS.check_answer(Context(tmp_path, {"answer": answer}))

    assert result["event"] == "rejected"
    message = result["meldung"]
    paths = [part.split(":")[0] for part in message.split(". ") if part]
    assert paths == fields
    assert _RAW not in message
    assert "4711" not in message


def test_check_answer_describes_rules_in_german(tmp_path):
    result = OPS.check_answer(Context(tmp_path, {"answer": {}}))

    assert result["meldung"] == (
        "antwort: fehlt; braucht einen Text. "
        "beleg: fehlt; leer, wenn die Antwort nicht im Text steht."
    )


@pytest.mark.parametrize(
    "answer",
    [
        {"antwort": "steht nicht im Text", "beleg": ""},
        {"antwort": "Ablauf.", "beleg": "festen Ablauf", "extra": 1},
    ],
    ids=["not-in-text", "extra-field"],
)
def test_check_answer_passes(tmp_path, answer):
    assert OPS.check_answer(Context(tmp_path, {"answer": answer})) == (
        "passed"
    )


def test_review_rejection_halts_and_accept_finishes(capsys, blindtest):
    workdir, store = blindtest
    finding = {"package": "fragen/01.txt", "reason": "verfehlt"}
    review = json.dumps({"event": "rejected", "findings": [finding]})
    profile = write_profile(
        workdir, mock_worker([reply("A"), reply("B")]),
        reviews=[review],
    )

    status = start(capsys, store, profile)
    assert status["status"] == "paused_interactive"
    assert status["state"] == "series.sample_decision"

    status = invoke(
        capsys, store, "resume", store.run_id,
        "--answer", json.dumps({"event": "accept"}),
    )
    assert status["status"] == "finished"
    merged = summary(workdir)
    assert merged["results"] == {
        "fragen/01.txt": {"antwort": "A", "beleg": ""},
        "fragen/02.txt": {"antwort": "B", "beleg": ""},
    }
    assert merged["accepted_sample_rejection"] == [finding]


class _RecordingAgent:
    """Hält jede Anfrage im Speicher und antwortet der Reihe nach."""

    locks_subagents = False
    answer_schema_cached = False

    def __init__(self, answers):
        self.requests = []
        self.answers = iter(answers)

    def send_turn(self, request):
        self.requests.append(request)
        return TurnResult(
            TurnStatus.OK, 0, next(self.answers), "", (), 0.0,
            session_id=f"session-{len(self.requests)}",
            usage={
                "input_tokens": 1, "output_tokens": 1,
                "cache_creation_input_tokens": 0,
                "cache_read_input_tokens": 0,
            },
        )


def test_review_sees_every_question_with_its_result(
    capsys, tmp_path, monkeypatch,
):
    # Mit n = 3 des Musters wären es drei Paare; die vierte Frage trennt
    # n = 1000 vom Standard.
    workdir, store = prepare(tmp_path, monkeypatch, questions=4)
    inner = _RecordingAgent([*(reply(str(n)) for n in range(4)), PASS])
    agent = agent_session(
        inner, "bestehend", "m", Effort.LOW, spec=BOOKED
    )
    monkeypatch.setattr(
        cli, "executors",
        lambda *_args, **_kw: {"worker": agent, "review": agent},
    )

    profile = write_profile(workdir, mock_worker([]))
    status = start(capsys, store, profile)

    assert status["status"] == "finished"
    review = inner.requests[-1].message
    pairs = [
        line for line in review.splitlines()
        if line.startswith("- fragen/")
    ]
    assert pairs == [
        f"- fragen/{n:02d}.txt → "
        f"results/accepted/fragen/{n:02d}.txt.json"
        for n in range(1, 5)
    ]
