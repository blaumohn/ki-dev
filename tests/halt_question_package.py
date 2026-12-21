"""Testpaket mit Fragen am Halt: Funktion → Halt → Funktion → Halt."""

import json

from ki_dev.run_store import RunStore
from tests.test_flow_package_external import init_workdir, invoke

FLOW_TEXT = '''\
name = "ask"
ops = "./ask"
start = "collect"
final = ["finished"]
transition = [
  { source = "collect", event = "asked", target = "ask" },
  { source = "ask", event = "accept", target = "save" },
  { source = "ask", event = "again", target = "save" },
  { source = "save", event = "saved", target = "confirm" },
  { source = "confirm", event = "more", target = "ask" },
  { source = "confirm", event = "accept", target = "finished" },
]

[vocabulary]
kinds = ["work", "machine", "final"]
events = ["asked", "accept", "again", "saved", "more"]
operations = ["turn", "collect", "save"]

[op.collect]
do = "collect"
input = []
output = { open_points = ["points"] }
success = "asked"

[op.save]
do = "save"
input = ["answers"]
output = "saved"
success = "saved"

[[state]]
id = "collect"
kind = "machine"
operation = [{ do = "collect" }]

[[state]]
id = "ask"
kind = "work"
operation = [{ do = "turn", template = "ask" }]
halt_questions = { input = "open_points", unanswered = "Bleibt offen." }

[[state]]
id = "save"
kind = "machine"
operation = [{ do = "save" }]

[[state]]
id = "confirm"
kind = "work"
operation = [{ do = "turn", template = "ask" }]

[[state]]
id = "finished"
kind = "final"
'''
HALT = 'halt_questions = { input = "open_points", ' \
    'unanswered = "Bleibt offen." }\n'
SECRET = "GEHEIM"
QUESTIONS = [
    {
        "kind": "finding", "text": "Satz unklar",
        "refs": [
            {"origin": "review", "value": "Zitat"},
            {"origin": "Datei", "value": "x", "path": "a", "line": 3},
        ],
        "suggestions": [
            {"text": "Kürzer", "refs": []},
            {"text": "Streichen", "refs": []},
        ],
        "free_text": False,
    },
    {
        "kind": "question", "text": "Welcher Titel?", "refs": [],
        "suggestions": [], "free_text": True,
    },
]
ANSWERS = [
    {"number": 1, "suggestion": 2}, {"number": 2, "text": "Titel"},
]


def ask_package(root, *, flow=FLOW_TEXT, questions=QUESTIONS):
    templates = root / "templates" / "ask"
    templates.mkdir(exist_ok=True)
    (templates / "ask.txt").write_text("Frage: ${bead}\n", "utf-8")
    (root / "ask.py").write_text(
        f"POINTS = {questions!r}\n\n\n"
        "def collect(ctx):\n    return {'points': POINTS}\n\n\n"
        "def save(ctx):\n    return ctx.inputs\n", "utf-8",
    )
    path = root / "ask.toml"
    path.write_text(flow, "utf-8")
    return path


def ask_start(tmp_path, capsys):
    work = json.dumps(str(init_workdir(tmp_path)))
    profile = tmp_path / "profile.toml"
    profile.write_text(
        f'workdir = {work}\naccess_profile = "read"\n[finalization]\n'
        f'target_workdir = {work}\ntarget_ref = "refs/heads/main"\n'
        'commit_message = "Ergebnis"\n', "utf-8",
    )
    invoke(
        capsys, "-f", "ask", "start", "x-1", "--profile", str(profile),
        "--run-id", "q", "--runs-dir", str(tmp_path / "runs"),
    )
    return ask_status(tmp_path, capsys)


def ask_status(tmp_path, capsys):
    out, _ = invoke(
        capsys, "-f", "ask", "status", "q",
        "--runs-dir", str(tmp_path / "runs"),
    )
    return json.loads(out)


def ask_resume(tmp_path, capsys, event, *, code=0, **fields):
    return invoke(
        capsys, "-f", "ask", "resume", "q",
        "--answer", json.dumps({"event": event, **fields}),
        "--runs-dir", str(tmp_path / "runs"), code=code,
    )


def run_files(tmp_path):
    run = tmp_path / "runs" / "q"
    return {
        path: path.read_bytes() for path in run.rglob("*")
        if path.is_file() and path.suffix in {".json", ".jsonl"}
    }


def saved(tmp_path):
    record = RunStore(tmp_path / "runs", "q").load_record()
    return record["data"]["saved"]
