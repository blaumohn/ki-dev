"""Executor ``openai-http`` gegen einen lokalen Testserver."""

from __future__ import annotations

import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from ki_dev.adapter.executors import TurnStatus
from ki_dev.adapter.executors.openai_http import OpenAIHttpAdapter
from ki_dev.adapter.registry import executor_specs
from ki_dev.flow.model import load_flow_file
from ki_dev.handoff.package import load_package_ops
from ki_dev.run_store import RunStore
from ki_dev.runner.call_ledger import CallLedger
from ki_dev.runner.profile import ProfileError, load_profile
from ki_dev.usage import UsageStatus
from tests.series_fixtures import (
    PASS,
    answer,
    invoke_series,
    series_fixture,  # noqa: F401
)
from tests.test_flow_package_external import (
    VALID_ANSWER,
    init_workdir,
    invoke,
)
from tests.test_flow_package_external import (
    external_package as external_package,
)
from tests.test_flow_package_external import (
    payload_package as payload_package,
)


def completion(content, prompt_tokens=7, completion_tokens=5, **usage):
    return json.dumps({
        "choices": [{"message": {"role": "assistant",
                                 "content": content}}],
        "usage": {"prompt_tokens": prompt_tokens,
                  "completion_tokens": completion_tokens, **usage},
    }).encode()


class ModelServer:
    """Beantwortet POSTs der Reihe nach mit ``replies`` (Status, Body)
    und hält die empfangenen Anfragen fest."""

    def __init__(self) -> None:
        self.replies: list[tuple[int, bytes]] = []
        self.requests: list[dict] = []
        self.paths: list[str] = []
        self.delay_s = 0.0
        server = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802 (Name aus http.server)
                length = int(self.headers["Content-Length"])
                server.requests.append(json.loads(self.rfile.read(length)))
                server.paths.append(self.path)
                time.sleep(server.delay_s)
                status, body = server.replies.pop(0)
                try:
                    self.send_response(status)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError):
                    pass  # Der Client gab nach seiner Zeitgrenze auf.

            def log_message(self, *_args):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base_url = f"http://127.0.0.1:{self.httpd.server_port}/v1"


@pytest.fixture
def server():
    model = ModelServer()
    thread = threading.Thread(target=model.httpd.serve_forever)
    thread.start()
    try:
        yield model
    finally:
        model.httpd.shutdown()
        model.httpd.server_close()
        thread.join()


def closed_port_url():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    return f"http://127.0.0.1:{port}/v1"


def adapter(base_url, **kwargs):
    return OpenAIHttpAdapter(
        base_url=base_url, model="lokal", timeout_s=5, **kwargs
    )


def test_schema_goes_along_as_response_format(server):
    server.replies.append((200, completion('{"name":"A"}')))
    schema = {"type": "object", "required": ["name"]}

    result = adapter(server.base_url + "/", max_tokens=64).complete(
        "Benenne", schema
    )

    assert result.ok
    assert result.stdout == '{"name":"A"}'
    assert server.paths == ["/v1/chat/completions"]
    assert server.requests == [{
        "model": "lokal",
        "messages": [{"role": "user", "content": "Benenne"}],
        "temperature": 0,
        "max_tokens": 64,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "answer", "schema": schema},
        },
    }]


def test_usage_is_measured_at_zero_cost(server):
    server.replies.append((200, completion("{}", total_tokens=12)))

    result = adapter(server.base_url).complete("frei", None)

    assert "response_format" not in server.requests[0]
    assert result.usage == {
        "input_tokens": 7, "output_tokens": 5,
        "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0,
        "cost_usd": 0.0,
    }
    event = result.usage_event
    assert (event.status, event.provider) == (
        UsageStatus.MEASURED, "local"
    )
    assert (event.tokens.fresh_input, event.tokens.output) == (7, 5)


def test_inconsistent_total_stays_partial(server):
    server.replies.append((200, completion("{}", total_tokens=99)))

    event = adapter(server.base_url).complete("x", None).usage_event

    assert event.status is UsageStatus.PARTIAL


def test_declared_without_quota():
    spec = executor_specs()["openai-http"]
    assert (spec.transport, spec.measures) == (
        "openai-http", {"budget"}
    )


def test_unreachable_server_is_a_start_error():
    result = adapter(closed_port_url()).complete("x", None)

    assert result.status is TurnStatus.START_ERROR
    assert "nicht erreichbar" in result.error


@pytest.mark.parametrize(
    ("reply", "reason"),
    [
        ((500, b"geheimer Fehlertext"), "antwortete mit HTTP 500"),
        ((200, b"<html>kein json"), "ist kein JSON"),
        ((200, json.dumps({"choices": [], "usage": {
            "prompt_tokens": 1, "completion_tokens": 1}}).encode()),
         "verletzt den Vertrag: choices: minItems"),
        ((200, completion("{}", prompt_tokens=1.0)),
         "verletzt den Vertrag: usage.prompt_tokens: type"),
        ((200, json.dumps({"choices": [
            {"message": {"content": "{}"}}]}).encode()),
         "verletzt den Vertrag: usage: required"),
    ],
    ids=["http-500", "no-json", "no-choice", "float-count", "no-usage"],
)
def test_bad_reply_is_a_failed_result(server, reply, reason):
    server.replies.append(reply)

    result = adapter(server.base_url).complete("x", None)

    assert result.status is TurnStatus.NONZERO_EXIT
    assert reason in result.error
    assert "geheim" not in result.error
    assert result.usage is None


def test_slow_server_times_out(server):
    server.delay_s = 0.5
    server.replies.append((200, completion("{}")))
    slow = OpenAIHttpAdapter(
        base_url=server.base_url, model="lokal", timeout_s=0.1
    )

    result = slow.complete("x", None)

    assert result.status is TurnStatus.TIMEOUT
    assert "Zeitueberschreitung" in result.error


# --- Ende zu Ende: Payload-Paket mit openai-http als Leser ---


def run_reader(tmp_path, capsys, base_url):
    work = init_workdir(tmp_path)
    profile = tmp_path / "lokal.toml"
    profile.write_text(
        f'workdir = {json.dumps(str(work))}\n'
        'access_profile = "read"\n'
        '[reader]\nexecutor = "openai-http"\n'
        f'base_url = {json.dumps(base_url)}\n'
        'model = "lokal"\n'
        '[params.save]\nprefix = "Probe"\n'
        '[finalization]\n'
        f'target_workdir = {json.dumps(str(work))}\n'
        'target_ref = "refs/heads/main"\ncommit_message = "Ergebnis"\n',
        "utf-8",
    )
    runs = tmp_path / "runs"
    out, err = invoke(
        capsys, "-f", "payload", "start", "x-1", "--profile",
        str(profile), "--run-id", "lokal", "--runs-dir", str(runs),
    )
    return json.loads(out), err, RunStore(runs, "lokal")


def test_run_takes_checked_fields_and_books_tokens(
    payload_package, tmp_path, capsys, server,
):
    server.replies += [
        (200, completion("Drei Funde, kein JSON")),
        (200, completion(VALID_ANSWER, 11, 4, total_tokens=15)),
    ]

    result, _, store = run_reader(tmp_path, capsys, server.base_url)

    assert result["status"] == "finished"
    data = store.load_record()["data"]
    assert data["saved"]["inputs"] == {
        "summary": "Drei Funde", "count": 3,
    }
    schema = load_package_ops(
        load_flow_file(payload_package)
    ).output_schemas["read"]
    assert [
        request["response_format"]["json_schema"]["schema"]
        for request in server.requests
    ] == [schema, schema]
    assert "Protokollfehler" in server.requests[1]["messages"][0][
        "content"
    ]
    totals = CallLedger(store).totals()
    assert (totals["calls"], totals["tokens"], totals["gaps"]) == (
        2, 12 + 15, []
    )
    assert totals["cost_usd"] == 0
    measured = [
        row for row in store.load_events() if row["event"] == "measured"
    ]
    assert measured
    assert not any("quota_left" in json.dumps(row) for row in measured)


def test_unreachable_server_pauses_the_run(
    payload_package, tmp_path, capsys,
):
    result, err, store = run_reader(tmp_path, capsys, closed_port_url())

    assert result["status"] != "finished"
    assert "nicht erreichbar" in result["reason"]
    assert "Traceback" not in err
    assert CallLedger(store).totals()["gaps"] == []


def test_reply_without_json_pauses_with_unknown_usage(
    payload_package, tmp_path, capsys, server,
):
    server.replies.append((200, b"<html>"))

    result, err, store = run_reader(tmp_path, capsys, server.base_url)

    assert result["status"] != "finished"
    assert "ist kein JSON" in result["reason"]
    assert "Traceback" not in err
    assert any(
        "Verbrauch eines Agentenaufrufs unbekannt" in gap
        for gap in CallLedger(store).totals()["gaps"]
    )


def test_series_sends_package_and_assignment_text(
    capsys, series, server,
):
    workdir, store, package = series
    package_text = json.dumps({
        "name": "Özlem", "literal": "${assignment}", "text": "ä" * 6000,
    }, ensure_ascii=False)
    assignment_text = "Übernimm den Namen aus dem Paket."
    (workdir / "packages/a.json").write_text(package_text, "utf-8")
    (workdir / "auftrag.md").write_text(assignment_text, "utf-8")
    (workdir / "pyproject.toml").write_text(
        "[tool.ki-dev.handoff]\nbase_max_chars = 8000\n", "utf-8",
    )
    (package / "templates/reihe/work.txt").write_text(
        "Auftrag:\n${assignment_text}\n\nPaket:\n${package_text}\n",
        "utf-8",
    )
    profile = workdir.parent / "profile.toml"
    profile.write_text(
        f'workdir = {json.dumps(str(workdir))}\n'
        'access_profile = "read"\n'
        '[worker]\nexecutor = "openai-http"\nmodel = "lokal"\n'
        f'base_url = {json.dumps(server.base_url)}\n'
        '[review]\nexecutor = "mock"\n'
        f'answers = {json.dumps([PASS])}\n'
        '[params.take]\npakete = "packages/a.json"\n'
        '[finalization]\n'
        f'target_workdir = {json.dumps(str(workdir))}\n'
        'target_ref = "HEAD"\ncommit_message = "Ergebnis"\n',
        "utf-8",
    )
    server.replies.append((200, completion(answer("Özlem"))))

    out, _ = invoke_series(
        capsys, store, "start", "x-1", "--run-id", store.run_id,
        "--profile", str(profile),
    )

    assert json.loads(out)["status"] == "finished"
    (request,) = server.requests
    (message,) = request["messages"]
    assert message["role"] == "user"
    assert f"Auftrag:\n{assignment_text}\n" in message["content"]
    assert f"Paket:\n{package_text}\n" in message["content"]


@pytest.mark.parametrize(
    ("fields", "error"),
    [
        ('model = "lokal"\n', "worker.base_url: required"),
        ('base_url = "127.0.0.1:8080"\nmodel = "lokal"\n',
         "worker.base_url: pattern"),
        ('base_url = "http://h/v1"\nmodel = "lokal"\neffort = "low"\n',
         "worker.effort: additionalProperties"),
    ],
    ids=["no-url", "no-scheme", "cli-field"],
)
def test_profile_checks_role_fields(tmp_path, fields, error):
    path = tmp_path / "profil.toml"
    path.write_text(
        'workdir = "/tmp"\naccess_profile = "read"\n'
        '[finalization]\ntarget_workdir = "/tmp"\n'
        'target_ref = "refs/heads/main"\ncommit_message = "m"\n'
        f'[worker]\nexecutor = "openai-http"\n{fields}',
        "utf-8",
    )
    with pytest.raises(ProfileError, match=error):
        load_profile(path)
